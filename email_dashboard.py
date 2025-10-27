import streamlit as st
import pandas as pd
import sqlite3
import imaplib
import smtplib
import email
from email.header import decode_header, make_header
from datetime import datetime, timedelta, timezone
import plotly.express as px
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import hashlib

# Add helpful indexes for faster queries and checkpointing
import ssl
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import numpy as np
import base64
import concurrent.futures
try:
    import keyring  # OS keychain for persistent secrets
    KEYRING_AVAILABLE = True
except Exception:
    keyring = None
    KEYRING_AVAILABLE = False

# Page configuration
st.set_page_config(
    page_title="Email Performance Dashboard",
    page_icon="📧",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Database setup
def init_database():
    conn = sqlite3.connect('email_performance.db')
    cursor = conn.cursor()
    # Set WAL for better concurrency and reasonable durability
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA temp_store=MEMORY")
        cursor.execute("PRAGMA mmap_size=268435456")  # 256MB if supported
        cursor.execute("PRAGMA busy_timeout=5000")
    except Exception:
        pass
    
    # Create tables
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS email_accounts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT UNIQUE,
            password_hash TEXT,
            smtp_server TEXT,
            smtp_port INTEGER,
            imap_server TEXT,
            imap_port INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS sent_emails (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            account_email TEXT,
            recipient TEXT,
            subject TEXT,
            sent_date DATE,
            sent_datetime TIMESTAMP,
            message_id TEXT UNIQUE,
            FOREIGN KEY (account_email) REFERENCES email_accounts (email)
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS daily_stats (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            account_email TEXT,
            date DATE,
            emails_sent INTEGER DEFAULT 0,
            target INTEGER DEFAULT 30,
            UNIQUE(account_email, date),
            FOREIGN KEY (account_email) REFERENCES email_accounts (email)
        )
    ''')
    
    conn.commit()
    # Add encrypted_password column if it does not exist
    try:
        cursor.execute("PRAGMA table_info(email_accounts)")
        cols = [r[1] for r in cursor.fetchall()]
        if 'encrypted_password' not in cols:
            cursor.execute('ALTER TABLE email_accounts ADD COLUMN encrypted_password TEXT')
            conn.commit()
        if 'display_name' not in cols:
            cursor.execute('ALTER TABLE email_accounts ADD COLUMN display_name TEXT')
            conn.commit()
    except Exception:
        pass
    # Ensure helpful indexes exist for faster queries and checkpointing
    try:
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_sent_emails_acct_dt ON sent_emails(account_email, sent_datetime)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_sent_emails_msgid ON sent_emails(message_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_daily_stats_acct_date ON daily_stats(account_email, date)")
        conn.commit()
    except Exception:
        pass
    # Migrate existing emails to lowercase for consistency
    try:
        migrate_emails_to_lower(conn)
    except Exception:
        pass
    conn.close()

def normalize_email(email_addr: str) -> str:
    return (email_addr or '').strip().lower()

def derive_display_name(email_addr: str) -> str:
    """Derive a friendly name from the email if no display name is provided.
    Takes the part before '@' and capitalizes the first character only.
    Example: 'john.doe@example.com' -> 'John.doe'
    """
    e = (email_addr or '').strip()
    local = e.split('@')[0] if '@' in e else e
    if not local:
        return e
    return local[0:1].upper() + local[1:]

# --- Persistent password storage via OS keyring ---
def keyring_set_password(email_addr: str, password: str) -> bool:
    try:
        if not KEYRING_AVAILABLE:
            return False
        keyring.set_password('email_dashboard', normalize_email(email_addr), password)
        return True
    except Exception:
        return False

def keyring_get_password(email_addr: str) -> str | None:
    try:
        if not KEYRING_AVAILABLE:
            return None
        return keyring.get_password('email_dashboard', normalize_email(email_addr))
    except Exception:
        return None

def migrate_emails_to_lower(conn):
    cursor = conn.cursor()
    # Get existing emails
    cursor.execute('SELECT email FROM email_accounts')
    rows = cursor.fetchall()
    for (email_addr,) in rows:
        lower = normalize_email(email_addr)
        if lower != email_addr:
            # Update email in email_accounts
            cursor.execute('UPDATE email_accounts SET email = ? WHERE email = ?', (lower, email_addr))
            # Update foreign references
            cursor.execute('UPDATE sent_emails SET account_email = ? WHERE account_email = ?', (lower, email_addr))
            cursor.execute('UPDATE daily_stats SET account_email = ? WHERE account_email = ?', (lower, email_addr))
    conn.commit()

def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest()

def verify_password(password, hash):
    return hashlib.sha256(password.encode()).hexdigest() == hash

def save_account(email_addr, password, smtp_server, smtp_port, imap_server, imap_port, display_name: str | None = None):
    conn = sqlite3.connect('email_performance.db')
    cursor = conn.cursor()
    email_addr = normalize_email(email_addr)
    password_hash = hash_password(password)
    
    try:
        # Store account info; encrypted_password no longer used
        cursor.execute('''
            INSERT OR REPLACE INTO email_accounts 
            (email, password_hash, smtp_server, smtp_port, imap_server, imap_port, encrypted_password, display_name)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (email_addr, password_hash, smtp_server, smtp_port, imap_server, imap_port, None, (display_name or '').strip() or None))
        conn.commit()
        return True
    except Exception as e:
        st.error(f"Error saving account: {e}")
        return False
    finally:
        conn.close()

def get_account_details(email_addr):
    conn = sqlite3.connect('email_performance.db')
    cursor = conn.cursor()
    email_addr = normalize_email(email_addr)
    cursor.execute('''
        SELECT smtp_server, smtp_port, imap_server, imap_port, password_hash
        FROM email_accounts WHERE email = ?
    ''', (email_addr,))
    
    result = cursor.fetchone()
    conn.close()
    return result

def get_encrypted_password(email_addr):
    """Fetch encrypted_password for account."""
    conn = sqlite3.connect('email_performance.db')
    cursor = conn.cursor()
    cursor.execute('SELECT encrypted_password FROM email_accounts WHERE email = ?', (normalize_email(email_addr),))
    row = cursor.fetchone()
    conn.close()
    return row[0] if row else None

def get_account_display_name(email_addr) -> str:
    conn = sqlite3.connect('email_performance.db')
    cursor = conn.cursor()
    cursor.execute('SELECT display_name, email FROM email_accounts WHERE email = ?', (normalize_email(email_addr),))
    row = cursor.fetchone()
    conn.close()
    if not row:
        e = normalize_email(email_addr)
        return derive_display_name(e)
    display_name, email_val = row
    if display_name and display_name.strip():
        return display_name.strip()
    # derive from email local part
    return derive_display_name(email_val or email_addr)

def set_account_display_name(email_addr, display_name: str):
    conn = sqlite3.connect('email_performance.db')
    cursor = conn.cursor()
    cursor.execute('UPDATE email_accounts SET display_name = ? WHERE email = ?', ((display_name or '').strip() or None, normalize_email(email_addr)))
    conn.commit()
    conn.close()

def list_accounts_with_names():
    conn = sqlite3.connect('email_performance.db')
    cursor = conn.cursor()
    cursor.execute('SELECT email, display_name FROM email_accounts ORDER BY created_at DESC')
    rows = cursor.fetchall()
    conn.close()
    result = []
    for e, n in rows:
        e_norm = normalize_email(e)
        name = n.strip() if n and n.strip() else derive_display_name(e_norm)
        result.append((e_norm, name))
    return result

def list_accounts():
    """Return list of saved account emails ordered by creation time."""
    conn = sqlite3.connect('email_performance.db')
    cursor = conn.cursor()
    try:
        cursor.execute('SELECT email FROM email_accounts ORDER BY created_at DESC')
        rows = cursor.fetchall()
        return [normalize_email(r[0]) for r in rows]
    finally:
        conn.close()

def delete_account(email_addr):
    """Delete an account and its related data (sent_emails, daily_stats)."""
    conn = sqlite3.connect('email_performance.db')
    cursor = conn.cursor()
    try:
        # Delete related data first (no ON DELETE CASCADE defined)
        norm_email = normalize_email(email_addr)
        cursor.execute('DELETE FROM sent_emails WHERE account_email = ?', (norm_email,))
        cursor.execute('DELETE FROM daily_stats WHERE account_email = ?', (norm_email,))
        cursor.execute('DELETE FROM email_accounts WHERE email = ?', (norm_email,))
        conn.commit()
        return True
    except Exception as e:
        st.error(f"Error deleting account: {e}")
        return False
    finally:
        conn.close()

def get_last_checkpoint(email_addr):
    """Return the latest sent_datetime stored for the account, or None."""
    conn = sqlite3.connect('email_performance.db')
    cursor = conn.cursor()
    try:
        cursor.execute('SELECT MAX(sent_datetime) FROM sent_emails WHERE account_email = ?', (email_addr,))
        row = cursor.fetchone()
        if row and row[0]:
            # SQLite returns string; parse to datetime
            try:
                return pd.to_datetime(row[0])
            except Exception:
                return None
        return None
    finally:
        conn.close()

def connect_to_imap(email_addr, password, imap_server, imap_port):
    try:
        # Create SSL context
        context = ssl.create_default_context()
        
        # Connect to IMAP server
        mail = imaplib.IMAP4_SSL(imap_server, imap_port, ssl_context=context)
        mail.login(email_addr, password)
        return mail
    except Exception as e:
        st.error(f"IMAP connection failed: {e}")
        return None

def _format_imap_date_english(dt: datetime) -> str:
    """Return date like '29-Sep-2025' with English month regardless of OS locale."""
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    return f"{dt.day:02d}-{months[dt.month-1]}-{dt.year}"

def _detect_sent_folder(mail) -> str | None:
    """Detect a selectable Sent mailbox.
    Strategy:
    1) Use LIST to find special-use flag \Sent if present.
    2) Try any mailbox whose name contains 'sent' (or common localized hints).
    3) Try common fallbacks.
    Only return a folder after mail.select(name) succeeds.
    """
    candidates = []
    try:
        typ, boxes = mail.list()
        if typ == 'OK' and boxes:
            parsed = []
            for raw in boxes:
                try:
                    line = raw.decode() if isinstance(raw, (bytes, bytearray)) else str(raw)
                except Exception:
                    line = str(raw)
                # Extract flags and name
                # Typical: (* \HasNoChildren \Sent) "/" "[Gmail]/Sent Mail"
                flags_start = line.find('(')
                flags_end = line.find(')')
                flags = line[flags_start+1:flags_end] if flags_start != -1 and flags_end != -1 else ''
                name = None
                if '"' in line:
                    parts = line.split('"')
                    if len(parts) >= 2:
                        name = parts[-2]
                if not name:
                    toks = line.split()
                    name = toks[-1] if toks else None
                parsed.append((flags.lower(), name))
            # 1) special-use \Sent
            for flags, name in parsed:
                if name and ('\\sent' in flags or ' sent ' in f" {flags} "):
                    try:
                        status, _ = mail.select(name, readonly=True)
                        if status == 'OK':
                            return name
                    except Exception:
                        pass
            # 2) names containing 'sent' or localized hints
            for _, name in parsed:
                if name and (('sent' in name.lower()) or ('gesendete' in name.lower())):
                    try:
                        status, _ = mail.select(name, readonly=True)
                        if status == 'OK':
                            return name
                    except Exception:
                        pass
    except Exception:
        pass
    # 3) common fallbacks
    for folder in [
        '[Gmail]/Sent Mail',
        '[Gmail]/Sent Messages',
        'Sent Items',
        'Sent Messages',
        'Sent',
        'INBOX.Sent',
        'Gesendete Elemente',
        'Gesendet'
    ]:
        try:
            status, _ = mail.select(folder, readonly=True)
            if status == 'OK':
                return folder
        except Exception:
            continue
    return None

def sync_sent_emails(email_addr, password, full_sync: bool = False, ui: bool | str = True):
    email_addr = normalize_email(email_addr)
    account_details = get_account_details(email_addr)
    if not account_details:
        st.error("Account not found. Please add your email account first.")
        return False
    
    smtp_server, smtp_port, imap_server, imap_port, password_hash = account_details
    
    if not verify_password(password, password_hash):
        st.error("Invalid password!")
        return False
    
    # Connect to IMAP
    mail = connect_to_imap(email_addr, password, imap_server, imap_port)
    if not mail:
        return False
    
    try:
        # Select sent folder (auto-detect with fallback)
        sent_folder = _detect_sent_folder(mail)
        if not sent_folder:
            st.error("Could not find sent folder")
            return False
        # Ensure the Sent mailbox is selected before searching
        status_sel, _ = mail.select(sent_folder, readonly=True)
        if status_sel != 'OK':
            # Show available boxes to help the user pick the right one
            try:
                typ, boxes = mail.list()
                names = []
                if typ == 'OK' and boxes:
                    for raw in boxes:
                        try:
                            line = raw.decode() if isinstance(raw, (bytes, bytearray)) else str(raw)
                        except Exception:
                            line = str(raw)
                        name = None
                        if '"' in line:
                            parts = line.split('"')
                            if len(parts) >= 2:
                                name = parts[-2]
                        if not name:
                            toks = line.split()
                            name = toks[-1] if toks else None
                        if name:
                            names.append(name)
                    st.warning("Couldn't open detected sent folder. Available mailboxes include:")
                    st.write(sorted(set(names)))
            except Exception:
                pass
            st.error(f"Failed to open sent folder: {sent_folder}")
            return False
        # Determine search window based on checkpoint unless Full Sync
        last_checkpoint = None if full_sync else get_last_checkpoint(email_addr)
        if last_checkpoint:
            # Buffer by 1 day to be safe; we'll still filter by datetime later
            since_date = _format_imap_date_english((last_checkpoint - timedelta(days=1)))
        else:
            # Default initial window
            since_date = _format_imap_date_english((datetime.now() - timedelta(days=90)))
        # Use tokenized args and SENTSINCE for better accuracy across servers
        status, message_ids = mail.search(None, 'SENTSINCE', since_date)
        if status != 'OK':
            # Fallback for servers without SENTSINCE
            status, message_ids = mail.search(None, 'SINCE', since_date)
        
        if status != 'OK':
            st.error("Failed to search emails")
            return False
        
        message_ids = message_ids[0].split()
        
        conn = sqlite3.connect('email_performance.db')
        cursor = conn.cursor()
        try:
            cursor.execute("PRAGMA busy_timeout=5000")
        except Exception:
            pass
        
        if ui == 'sidebar':
            progress_bar = st.sidebar.progress(0)
            status_text = st.sidebar.empty()
        else:
            progress_bar = st.progress(0) if ui else None
            status_text = st.empty() if ui else None
        
        new_emails = 0
        inserted_since_commit = 0
        
        for i, msg_id in enumerate(message_ids):
            try:
                # Fetch email
                # Fetch only headers to minimize bandwidth (Message-ID, Subject, To, Date)
                status, msg_data = mail.fetch(msg_id, '(BODY.PEEK[HEADER.FIELDS (Message-ID Subject To Date)])')
                if status != 'OK':
                    # Fallbacks for servers with limited FETCH support
                    status, msg_data = mail.fetch(msg_id, '(RFC822.HEADER)')
                if status != 'OK':
                    status, msg_data = mail.fetch(msg_id, '(RFC822)')
                if status != 'OK':
                    continue
                
                # msg_data may contain multiple parts; take the bytes payload
                payload = None
                try:
                    if isinstance(msg_data, (list, tuple)) and len(msg_data) > 0:
                        first = msg_data[0]
                        if isinstance(first, (list, tuple)) and len(first) >= 2 and isinstance(first[1], (bytes, bytearray)):
                            payload = first[1]
                        elif isinstance(first, (bytes, bytearray)):
                            payload = first
                except Exception:
                    payload = None
                if not payload:
                    continue
                msg = email.message_from_bytes(payload)
                
                # Extract email details
                message_id = msg.get('Message-ID', '')
                try:
                    subject = str(make_header(decode_header(msg.get('Subject', '') or '')))
                except Exception:
                    raw_subj = msg.get('Subject', '') or ''
                    subject = raw_subj if isinstance(raw_subj, str) else ''
                
                to_header = msg.get('To', '')
                date_header = msg.get('Date', '')
                
                # Parse date
                try:
                    sent_datetime = email.utils.parsedate_to_datetime(date_header)
                    # Normalize to UTC-naive for stable comparisons and storage
                    if isinstance(sent_datetime, datetime):
                        if sent_datetime.tzinfo is not None and sent_datetime.tzinfo.utcoffset(sent_datetime) is not None:
                            sent_datetime = sent_datetime.astimezone(timezone.utc).replace(tzinfo=None)
                    sent_date = sent_datetime.date()
                    
                    # Skip weekends
                    if sent_datetime.weekday() >= 5:  # Saturday = 5, Sunday = 6
                        continue
                    # If we have a checkpoint, skip emails at or before it (incremental)
                    if last_checkpoint and sent_datetime <= last_checkpoint:
                        continue
                        
                except:
                    continue
                
                # Insert into database
                try:
                    cursor.execute('''
                        INSERT OR IGNORE INTO sent_emails
                        (account_email, recipient, subject, sent_date, sent_datetime, message_id)
                        VALUES (?, ?, ?, ?, ?, ?)
                    ''', (email_addr, to_header, subject, sent_date, sent_datetime, message_id))
                    
                    if cursor.rowcount > 0:
                        new_emails += 1
                        inserted_since_commit += 1
                        # Commit periodically to avoid losing progress on long runs and reduce lock contention
                        if inserted_since_commit % 100 == 0:
                            conn.commit()
                except Exception as e:
                    continue
                
                # Update progress
                if ui and progress_bar is not None and status_text is not None:
                    progress = (i + 1) / max(1, len(message_ids))
                    progress_bar.progress(progress)
                    status_text.text(f"Processing emails... {i+1}/{len(message_ids)}")
                
            except Exception as e:
                continue
        
        # Update daily stats
        # Update daily stats excluding internal emails
        cursor.execute('''
            INSERT OR REPLACE INTO daily_stats (account_email, date, emails_sent)
            SELECT account_email, sent_date, COUNT(*) as emails_sent
            FROM sent_emails 
            WHERE account_email = ?
              AND LOWER(COALESCE(recipient, '')) NOT LIKE '%@dithetoaccountants.co.za%'
            GROUP BY account_email, sent_date
        ''', (email_addr,))
        
        conn.commit()
        conn.close()
        mail.logout()
        
        if ui and progress_bar is not None and status_text is not None:
            progress_bar.progress(1.0)
            status_text.text(f"Sync completed! Added {new_emails} new emails.")
        
        return True
        
    except Exception as e:
        st.error(f"Error syncing emails: {e}")
        return False

def get_performance_data(email_addr, days=90):
    conn = sqlite3.connect('email_performance.db')
    
    # Recompute daily stats from sent_emails to ensure internal emails and weekends are excluded
    query = '''
        SELECT 
            date(sent_date) AS date,
            COUNT(*) AS emails_sent
        FROM sent_emails
        WHERE account_email = ?
          AND date(sent_date) >= date('now', '-{} days')
          AND LOWER(COALESCE(recipient, '')) NOT LIKE '%@dithetoaccountants.co.za%'
          AND CAST(strftime('%w', sent_date) AS INTEGER) BETWEEN 1 AND 5
        GROUP BY date(sent_date)
        ORDER BY date(sent_date) DESC
    '''.format(days)
    
    df = pd.read_sql_query(query, conn, params=(email_addr,))
    conn.close()
    
    if not df.empty:
        df['date'] = pd.to_datetime(df['date'])
        df['target'] = 30
        # Compute performance level in Python for clarity
        def perf_level(x):
            if x == 0:
                return 'No Activity'
            if x < 5:
                return 'Low'
            if x < 10:
                return 'Below Avg'
            if x < 15:
                return 'Moderate'
            if x < 20:
                return 'Above Avg'
            if x < 25:
                return 'Good'
            if x < 30:
                return 'Close'
            if x >= 30:
                return 'Target'
            return 'Trace'
        df['performance_level'] = df['emails_sent'].apply(perf_level)
        df['day_name'] = df['date'].dt.day_name()
        df['week_start'] = df['date'] - pd.to_timedelta(df['date'].dt.dayofweek, unit='d')
    
    return df

def create_performance_chart(df):
    if df.empty:
        return go.Figure()
    
    # Define colors for performance levels
    color_map = {
        'No Activity': '#FF0000',
        'Low': '#FFA500',
        'Below Avg': '#FFFF00',
        'Moderate': '#ADFF2F',
        'Above Avg': '#90EE90',
        'Good': '#32CD32',
        'Close': '#228B22',
        'Target': '#006400',
        'Trace': '#000000'
    }
    
    fig = go.Figure()
    
    # Add bars for each performance level
    for level in color_map.keys():
        level_data = df[df['performance_level'] == level]
        if not level_data.empty:
            fig.add_trace(go.Bar(
                x=level_data['date'],
                y=level_data['emails_sent'],
                name=level,
                marker_color=color_map[level],
                text=level_data['emails_sent'],
                textposition='outside',
                hovertemplate='<b>%{x}</b><br>Emails: %{y}<br>Level: ' + level + '<extra></extra>'
            ))
    
    # Add target line
    fig.add_hline(y=30, line_dash="dash", line_color="red", 
                  annotation_text="Target: 30", annotation_position="right")
    
    # Add average line
    avg_emails = df['emails_sent'].mean()
    fig.add_hline(y=avg_emails, line_dash="dash", line_color="gray",
                  annotation_text=f"Average: {avg_emails:.1f}", annotation_position="left")
    
    fig.update_layout(
        title="Email Performance Dashboard",
        xaxis_title="Date",
        yaxis_title="Number of Emails",
        hovermode='x unified',
        showlegend=True,
        height=600,
        bargap=0.1
    )
    
    # Only show weekday ticks and format labels as 'Thu - 18/09'
    weekday_dates = sorted(pd.to_datetime(df['date']).dt.normalize().unique().tolist())
    weekday_labels = [pd.to_datetime(d).strftime('%a - %d/%m') for d in weekday_dates]
    fig.update_xaxes(tickmode='array', tickvals=weekday_dates, ticktext=weekday_labels)
    
    # Add week labels at top spanning full weeks
    if 'week_start' in df.columns and not df.empty:
        max_y = max(35, (df['emails_sent'].max() if 'emails_sent' in df.columns else 30) + 5)
        for ws in sorted(df['week_start'].dropna().unique()):
            try:
                week_no = pd.to_datetime(ws).isocalendar().week
                x0 = pd.to_datetime(ws)
                x1 = x0 + pd.Timedelta(days=6)
                fig.add_vrect(
                    x0=x0, x1=x1,
                    fillcolor="rgba(0,0,0,0)", line_width=0,
                    annotation_text=f"Week {int(week_no)}",
                    annotation_position="top left",
                )
            except Exception:
                continue
    
    return fig

def create_weekly_summary(df):
    if df.empty:
        return pd.DataFrame()
    
    weekly_stats = df.groupby('week_start').agg({
        'emails_sent': ['sum', 'mean', 'count'],
        'target': 'first'
    }).round(1)
    weekly_stats.columns = ['Total Emails', 'Daily Average', 'Active Days', 'Daily Target']
    weekly_stats = weekly_stats.reset_index()
    # Sort latest week first
    weekly_stats = weekly_stats.sort_values('week_start', ascending=False)
    # Week label
    weekly_stats['Week'] = pd.to_datetime(weekly_stats['week_start']).dt.isocalendar().week.astype(int)
    # Weekly target = 5 workdays * 30
    weekly_stats['Weekly Target'] = 5 * 30
    # Achievement
    weekly_stats['Target Achievement %'] = (weekly_stats['Total Emails'] / weekly_stats['Weekly Target'] * 100).round(1)
    # Total formatted as X/150
    weekly_stats['Total (X/150)'] = weekly_stats['Total Emails'].astype(int).astype(str) + '/' + weekly_stats['Weekly Target'].astype(int).astype(str)
    # Reorder and rename columns as requested
    weekly_stats = weekly_stats[['Week', 'Total (X/150)', 'Daily Average', 'Active Days', 'Target Achievement %']]
    weekly_stats['Week'] = weekly_stats['Week'].apply(lambda w: f"Week {w}")
    return weekly_stats

def style_weekly_summary(df_weekly):
    # Color rows based on Target Achievement %
    def color_row(row):
        val = row['Target Achievement %']
        if pd.isna(val):
            color = '#ffffff'
        elif val >= 100:
            color = '#d4edda'  # green
        elif val >= 80:
            color = '#fff3cd'  # yellow
        else:
            color = '#f8d7da'  # red
        return [f'background-color: {color}'] * len(row)
    try:
        return df_weekly.style.apply(color_row, axis=1)
    except Exception:
        return df_weekly

def create_weekly_histogram(df):
    if df.empty:
        return go.Figure()
    weekly_df = df.groupby('week_start', as_index=False)['emails_sent'].sum()
    weekly_df = weekly_df.sort_values('week_start')
    # Create ISO week number labels like 'Week 36'
    weekly_df['week_label'] = weekly_df['week_start'].dt.isocalendar().week.astype(int).apply(lambda w: f"Week {w}")
    category_order = weekly_df['week_label'].tolist()
    fig = px.bar(
        weekly_df,
        x='week_label',
        y='emails_sent',
        title='Weekly Email Volume (Clients Only)'
    )
    # Add numbers on top of bars
    fig.update_traces(text=weekly_df['emails_sent'], textposition='outside')
    fig.update_layout(
        xaxis_title='Week Number',
        yaxis_title='Emails Sent',
        bargap=0.4,       # gap between bars
        bargroupgap=0.5,  # additional spacing if multiple groups (future-proof)
        xaxis={'categoryorder': 'array', 'categoryarray': category_order},
        uniformtext_minsize=8,
        uniformtext_mode='hide'
    )
    return fig

# Initialize database
init_database()

# Sidebar for account management (multi-account)
st.sidebar.title("📧 Email Accounts")

# Initialize session state for selected account and per-session passwords
if 'active_account' not in st.session_state:
    st.session_state.active_account = None
if 'session_passwords' not in st.session_state:
    st.session_state.session_passwords = {}
# master_key removed; we use OS keyring for persistence

# Add/Update Account moved to Manage tab

# Master key removed

# List and manage accounts
accounts = list_accounts()
accounts_with_names = list_accounts_with_names()
name_map = {e: n for e, n in accounts_with_names}
if accounts and not st.session_state.active_account:
    st.session_state.active_account = accounts[0]

full_sync_flag = st.sidebar.checkbox("Force Full Sync", value=False, help="When enabled, ignores checkpoint and re-downloads recent history.")

# Sidebar: Sync section listing all accounts (no 'active' sync button)
st.sidebar.markdown("---")
st.sidebar.subheader("Sync Accounts")
all_accs = list_accounts()
if all_accs:
    for acc in all_accs:
        disp = name_map.get(acc, acc)
        last_cp = get_last_checkpoint(acc)
        if last_cp is not None:
            try:
                ts = pd.to_datetime(last_cp)
                ts_str = pd.to_datetime(ts).strftime('%Y-%m-%d %H:%M:%S')
            except Exception:
                ts_str = str(last_cp)
        else:
            ts_str = "None"
        st.sidebar.caption(f"{disp} ({acc})\nLast sync: {ts_str}")
        if st.sidebar.button("🔄 Sync", key=f"sb_sync_{acc}"):
            # Gather password: session -> keyring
            pwd = st.session_state.session_passwords.get(acc)
            if not pwd:
                pwd = keyring_get_password(acc)
            if not pwd:
                st.sidebar.error(f"No password available for {acc}. Use Manage tab to store it.")
            else:
                with st.spinner(f"Syncing {disp}..."):
                    if sync_sent_emails(acc, pwd, full_sync=full_sync_flag, ui='sidebar'):
                        keyring_set_password(acc, pwd)
                        st.success(f"{disp} synced.")
                        st.rerun()
else:
    st.sidebar.caption("No accounts saved yet.")

# Sidebar: Global sync all
if st.sidebar.button("🔄 Sync All Accounts"):
    with st.spinner("Syncing all accounts in parallel..."):
        accounts_to_sync = []
        for acc in list_accounts():
            pwd = st.session_state.session_passwords.get(acc)
            if not pwd:
                # Try keyring first
                pwd = keyring_get_password(acc)
            if pwd:
                accounts_to_sync.append((acc, pwd))

        results = {}
        errors = {}
        total = len(accounts_to_sync)
        done = 0
        sb_progress = st.sidebar.progress(0)
        sb_status = st.sidebar.empty()
        # Use a reasonable worker cap to avoid overwhelming the server
        max_workers = min(4, max(1, len(accounts_to_sync)))
        if accounts_to_sync:
            with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
                futures = {
                    executor.submit(sync_sent_emails, acc, pwd, full_sync=full_sync_flag, ui=False): acc
                    for acc, pwd in accounts_to_sync
                }
                for fut in concurrent.futures.as_completed(futures):
                    acc = futures[fut]
                    try:
                        ok = bool(fut.result())
                        results[acc] = ok
                        if ok:
                            # Persist password in keyring if not already
                            if not keyring_get_password(acc):
                                keyring_set_password(acc, dict(accounts_to_sync)[acc])
                    except Exception as e:
                        errors[acc] = str(e)
                    finally:
                        done += 1
                        if total:
                            sb_progress.progress(done/total)
                            sb_status.text(f"Syncing all... {done}/{total}")
        ok_count = sum(1 for v in results.values() if v)
        skipped = len(list_accounts()) - len(accounts_to_sync)
        st.success(f"Parallel sync finished. Success: {ok_count}, Skipped (no password): {skipped}, Failed: {len(errors)}")
        if errors:
            with st.expander("Sync errors"):
                for acc, msg in errors.items():
                    st.write(f"{acc}: {msg}")
        st.rerun()

 # Manage accounts UI moved into the '⚙️ Manage Accounts' tab below.

# Main Dashboard
st.title("📊 Email Performance Dashboard")

# App Tabs: Individual, Team, Manage Accounts
tab_team, tab_individual, tab_manage = st.tabs(["👥 Team Overview", "👤 Individual Account", "⚙️ Manage Accounts"])

with tab_team:
    # Team bar chart: total emails by account for a selectable duration (shown first)
    st.subheader("Team Volume by Account")
    duration = st.selectbox(
        "Duration",
        options=[
            "Today",
            "Yesterday",
            "This Week",
            "Last 1 week",
            "Last 2 weeks",
            "Last 4 weeks",
            "Last 8 weeks",
            "Last 12 weeks",
        ],
        index=2,
        key="team_bar_duration",
    )
    today = pd.Timestamp.today().normalize()
    if duration == "Today":
        start_date = today
        end_date = today
    elif duration == "Yesterday":
        start_date = today - pd.Timedelta(days=1)
        end_date = start_date
    elif duration == "This Week":
        start_date = today - pd.to_timedelta(today.weekday(), unit='d')  # Monday
        end_date = today
    else:
        weeks = int(duration.split()[1])  # parse N from "Last N weeks"
        start_date = today - pd.Timedelta(days=7 * weeks)
        end_date = today

    # Query totals per account within range (weekdays only, exclude internal domain)
    conn = sqlite3.connect('email_performance.db')
    q = '''
        SELECT account_email, COUNT(*) AS emails_sent
        FROM sent_emails
        WHERE date(sent_date) BETWEEN date(?) AND date(?)
          AND LOWER(COALESCE(recipient, '')) NOT LIKE '%@dithetoaccountants.co.za%'
          AND CAST(strftime('%w', sent_date) AS INTEGER) BETWEEN 1 AND 5
        GROUP BY account_email
    '''
    bar_df = pd.read_sql_query(q, conn, params=(start_date.strftime('%Y-%m-%d'), end_date.strftime('%Y-%m-%d')))
    conn.close()

    # Ensure all accounts appear, including zeros
    accounts_with_names = list_accounts_with_names()
    name_map = {e: n for e, n in accounts_with_names}
    frame = pd.DataFrame({
        'account_email': [e for e, _ in accounts_with_names],
    })
    bar_df = frame.merge(bar_df, on='account_email', how='left').fillna({'emails_sent': 0})
    bar_df['emails_sent'] = bar_df['emails_sent'].astype(int)
    bar_df['display_name'] = bar_df['account_email'].map(name_map)

    # Compute period target (workdays * 30)
    period_days = pd.date_range(start=start_date, end=end_date, freq='D')
    workdays = sum(d.weekday() < 5 for d in period_days)
    period_target = workdays * 30

    # Color code bars: 0=red, 1-29=amber, 30+=green
    def bucket_color(n):
        if n >= 30:
            return '>=30'
        if n == 0:
            return '0'
        return '1-29'
    bar_df['bucket'] = bar_df['emails_sent'].apply(bucket_color)
    color_map = {
        '0': '#FF0000',
        '1-29': '#FFD54F',
        '>=30': '#2E7D32'
    }

    fig_bar = px.bar(
        bar_df.sort_values('emails_sent', ascending=False),
        x='display_name',
        y='emails_sent',
        color='bucket',
        color_discrete_map=color_map,
        title=f"Emails by Account ({duration})",
        text='emails_sent'
    )
    fig_bar.update_traces(textposition='outside')
    # Add target line if multi-day
    if period_target > 0 and len(period_days) > 1:
        fig_bar.add_hline(y=period_target, line_dash="dash", line_color="red", annotation_text=f"Target: {period_target}")
    fig_bar.update_layout(xaxis_title='Account', yaxis_title='Emails Sent')
    st.plotly_chart(fig_bar, use_container_width=True)

    # Time selector for team heatmap (placed directly above the heatmap it affects)
    weeks_back_team = st.selectbox(
        "📅 Team Time Period",
        options=[1, 2, 4, 8, 12, 26, 52],
        index=0,
        key="team_weeks_back",
        format_func=lambda w: f"Last {w} week{'s' if w != 1 else ''}"
    )
    days_window = weeks_back_team * 7

    # Build matrix of accounts x day with emails_sent
    conn = sqlite3.connect('email_performance.db')
    query = f'''
        SELECT account_email, date(sent_date) AS date, COUNT(*) AS emails_sent
        FROM sent_emails
        WHERE date(sent_date) >= date('now', '-{days_window} days')
          AND LOWER(COALESCE(recipient, '')) NOT LIKE '%@dithetoaccountants.co.za%'
          AND CAST(strftime('%w', sent_date) AS INTEGER) BETWEEN 1 AND 5
        GROUP BY account_email, date(sent_date)
    '''
    team_df = pd.read_sql_query(query, conn)
    conn.close()
    if team_df.empty:
        st.info("No data available for team heatmap. Sync accounts first.")
    else:
        # Normalize dates to midnight to ensure exact alignment
        team_df['date'] = pd.to_datetime(team_df['date']).dt.normalize()
        # Create full date range on weekdays only within window
        today_norm = pd.Timestamp.today().normalize()
        all_dates = pd.date_range(end=today_norm, periods=days_window, freq='D')
        all_dates = all_dates[all_dates.weekday < 5]
        accounts_list = sorted(list_accounts())
        accounts_with_names = list_accounts_with_names()
        name_map = {e: n for e, n in accounts_with_names}
        # Pivot
        pivot = team_df.pivot_table(index='account_email', columns='date', values='emails_sent', aggfunc='sum')
        # Ensure all accounts and all selected dates are present in the grid
        pivot = pivot.reindex(index=accounts_list, columns=sorted(all_dates)).fillna(0)
        z = pivot.values
        # Color scale where 0 is red and >=30 is green
        colorscale = [
            [0.0, '#FF0000'],   # red at 0
            [0.5, '#FFD54F'],   # amber at ~15
            [1.0, '#2E7D32']    # green at 30+
        ]
        fig_heat = px.imshow(
            z,
            x=[d.strftime('%a\n%d/%m') for d in pivot.columns],
            y=[name_map.get(e, e) for e in pivot.index],
            color_continuous_scale=colorscale,
            zmin=0,
            zmax=30,
            aspect='auto',
            origin='lower'
        )
        # Show actual counts as text
        fig_heat.update_traces(text=np.vectorize(lambda v: str(int(v)))(z), texttemplate="%{text}", textfont_size=10)
        fig_heat.update_layout(
            title="Team Email Heatmap (Green at 30/day)",
            coloraxis_showscale=False,
            xaxis_title="Date",
            yaxis_title="Account",
            height=300 + 20 * max(3, len(pivot.index))
        )
        st.plotly_chart(fig_heat, use_container_width=True)
        with st.expander("🔎 Debug team data (optional)"):
            st.caption("Rows shown are filtered (weekdays, clients only) and within the selected window.")
            st.write("team_df sample:", team_df.head(20))
            st.write("pivot shape:", pivot.shape)
            st.dataframe(pivot, use_container_width=True)

with tab_individual:
    st.subheader("Individual Account")
    if accounts:
        # Build dropdown of accounts with display names
        options = [f"{name_map.get(e, e)} ({e})" for e in accounts]
        # Determine default index based on current active account
        try:
            default_idx = accounts.index(st.session_state.active_account) if st.session_state.active_account in accounts else 0
        except Exception:
            default_idx = 0
        selection = st.selectbox("Select account", options=options, index=default_idx, key="indiv_account_select")
        # Map selection back to email
        selected_email = accounts[options.index(selection)] if options else None
        if selected_email and selected_email != st.session_state.active_account:
            st.session_state.active_account = selected_email
        acc = st.session_state.active_account or selected_email
        if acc:
            # Last sync info
            last_cp = get_last_checkpoint(acc)
            if last_cp is not None:
                try:
                    ts = pd.to_datetime(last_cp)
                    last_sync_str = pd.to_datetime(ts).strftime('%Y-%m-%d %H:%M:%S')
                except Exception:
                    last_sync_str = str(last_cp)
            else:
                last_sync_str = "None"
            st.caption(f"Last synced email: {last_sync_str}")

            # Time period selector (in weeks)
            col1, col2, col3 = st.columns([2, 2, 1])
            with col1:
                weeks_back = st.selectbox(
                    "📅 Time Period",
                    options=[1, 2, 4, 8, 12, 26, 52],
                    index=2,
                    key="indiv_weeks_back",
                    format_func=lambda w: f"Last {w} week{'s' if w != 1 else ''}"
                )

            # Load data
            df = get_performance_data(acc, weeks_back * 7)

            if df.empty:
                st.warning("No email data found. Please sync this account first.")
            else:
                # Key metrics
                col1, col2, col3, col4 = st.columns(4)

                total_emails = df['emails_sent'].sum()
                avg_daily = df['emails_sent'].mean()
                target_days = len(df[df['emails_sent'] >= 30])
                achievement_rate = (target_days / len(df) * 100) if len(df) > 0 else 0

                with col1:
                    st.metric("📧 Total Emails", f"{total_emails:,}")

                with col2:
                    st.metric("📈 Daily Average", f"{avg_daily:.1f}")

                with col3:
                    st.metric("🎯 Target Days", f"{target_days}/{len(df)}")

                with col4:
                    st.metric("✅ Achievement Rate", f"{achievement_rate:.1f}%")

                # Performance Chart
                st.subheader("📊 Daily Performance")
                fig = create_performance_chart(df)
                st.plotly_chart(fig, use_container_width=True)

                # Weekly Summary (show all weeks from all available data)
                st.subheader("📅 Weekly Summary")
                df_all_weeks = get_performance_data(acc, days=3650)
                weekly_df = create_weekly_summary(df_all_weeks)
                if not weekly_df.empty:
                    styled_weekly = style_weekly_summary(weekly_df)
                    st.dataframe(styled_weekly, use_container_width=True)

                # Weekly Histogram (clients only; excludes weekends and internal domain)
                st.subheader("📦 Weekly Histogram (Clients Only)")
                fig_weekly = create_weekly_histogram(df)
                st.plotly_chart(fig_weekly, use_container_width=True)

                # Performance Distribution and Trend
                col1, col2 = st.columns(2)

                with col1:
                    st.subheader("🎨 Performance Distribution")
                    perf_counts = df['performance_level'].value_counts()
                    color_discrete_map = {
                        'No Activity': '#FF0000',
                        'Low': '#FFA500',
                        'Below Avg': '#FFFF00',
                        'Moderate': '#ADFF2F',
                        'Above Avg': '#90EE90',
                        'Good': '#32CD32',
                        'Close': '#228B22',
                        'Target': '#006400',
                        'Trace': '#000000'
                    }
                    fig_pie = px.pie(
                        values=perf_counts.values,
                        names=perf_counts.index,
                        color=perf_counts.index,
                        color_discrete_map=color_discrete_map
                    )
                    st.plotly_chart(fig_pie, use_container_width=True)

                with col2:
                    st.subheader("📈 Trend Analysis")
                    df_sorted = df.sort_values('date')
                    fig_trend = px.line(
                        df_sorted,
                        x='date',
                        y='emails_sent',
                        title="Email Volume Trend"
                    )
                    fig_trend.add_hline(y=30, line_dash="dash", line_color="red")
                    weekday_dates_trend = sorted(pd.to_datetime(df_sorted['date']).dt.normalize().unique().tolist())
                    weekday_labels_trend = [pd.to_datetime(d).strftime('%a - %d/%m') for d in weekday_dates_trend]
                    fig_trend.update_xaxes(tickmode='array', tickvals=weekday_dates_trend, ticktext=weekday_labels_trend)
                    st.plotly_chart(fig_trend, use_container_width=True)
    else:
        st.info("No accounts saved yet. Use the Manage tab to add one.")

with tab_manage:
    st.markdown("## Manage Saved Accounts")
    # Add / Update Account form (moved from sidebar)
    with st.expander("➕ Add / Update Account", expanded=False):
        email_addr_new = st.text_input("Email Address", placeholder="user@domain.com", key="new_email")
        display_name_new = st.text_input("Display Name (optional)", placeholder="e.g., John Doe", key="new_display_name")
        password_new = st.text_input("Password (used to verify and for syncing)", type="password", key="new_pass")
        colA, colB = st.columns(2)
        with colA:
            smtp_server = st.text_input(
                "SMTP Server",
                value="mail.dithetoaccountants.co.za",
                placeholder="smtp.domain.com",
                key="smtp_server"
            )
            smtp_port = st.number_input(
                "SMTP Port",
                value=587,
                min_value=1,
                max_value=65535,
                key="smtp_port"
            )
        with colB:
            imap_server = st.text_input(
                "IMAP Server",
                value="mail.dithetoaccountants.co.za",
                placeholder="imap.domain.com",
                key="imap_server"
            )
            imap_port = st.number_input(
                "IMAP Port",
                value=993,
                min_value=1,
                max_value=65535,
                key="imap_port"
            )
        if st.button("💾 Save Account", key="save_account_btn"):
            if email_addr_new and password_new and smtp_server and imap_server:
                if save_account(email_addr_new, password_new, smtp_server, smtp_port, imap_server, imap_port, display_name=display_name_new):
                    st.success("Account saved successfully!")
                    # Store password for session and keyring
                    st.session_state.session_passwords[email_addr_new] = password_new
                    keyring_set_password(email_addr_new, password_new)
                    if not st.session_state.active_account:
                        st.session_state.active_account = email_addr_new
                    st.rerun()
            else:
                st.error("Please fill in all fields!")

    if accounts:
        for acc in accounts:
            disp = name_map.get(acc, acc)
            with st.expander(f"{disp} ({acc})", expanded=(acc == st.session_state.active_account)):
                # Select account
                if st.button("✅ Select", key=f"select_{acc}"):
                    st.session_state.active_account = acc
                    st.rerun()
                # Edit display name
                new_name = st.text_input("Display Name", value=disp, key=f"name_{acc}")
                if st.button("💾 Save Name", key=f"save_name_{acc}"):
                    set_account_display_name(acc, new_name)
                    st.success("Name updated.")
                    st.rerun()
                # Password input and actions
                pwd_key = f"pwd_{acc}"
                pwd_val = st.text_input("Password (for IMAP sync)", type="password", key=pwd_key)
                col1, col2, col3 = st.columns([1, 1, 1])
                with col1:
                    if st.button("🔑 Store", key=f"store_{acc}"):
                        if pwd_val:
                            st.session_state.session_passwords[acc] = pwd_val
                            if keyring_set_password(acc, pwd_val):
                                st.success("Password stored securely (device keychain).")
                            else:
                                st.info("Stored for this session. Install 'keyring' for persistence.")
                        else:
                            st.error("Enter a password to store.")
                with col2:
                    if st.button("🔄 Sync", key=f"sync_{acc}"):
                        pwd = st.session_state.session_passwords.get(acc) or pwd_val or keyring_get_password(acc)
                        if not pwd:
                            st.error("Please enter or store the password for this account to sync.")
                        else:
                            with st.spinner("Syncing emails..."):
                                if sync_sent_emails(acc, pwd, full_sync=full_sync_flag):
                                    keyring_set_password(acc, pwd)
                                    st.success("Emails synced successfully!")
                                    st.rerun()
                with col3:
                    if st.button("🗑️ Delete", key=f"del_{acc}"):
                        if delete_account(acc):
                            st.success("Account deleted.")
                            if acc in st.session_state.session_passwords:
                                del st.session_state.session_passwords[acc]
                            if st.session_state.active_account == acc:
                                remaining = list_accounts()
                                st.session_state.active_account = remaining[0] if remaining else None
                            st.rerun()
    else:
        st.info("No accounts saved yet. Add an account above to get started.")

    
st.markdown("""
    ## Features:
    - 🔐 **Secure Login**: Your credentials are hashed and stored securely
    - 📧 **IMAP Integration**: Automatically sync sent emails from your account
    - 📊 **Performance Tracking**: Track daily email sending against your 30-email target
    - 📅 **Workday Focus**: Only counts Monday-Friday emails
    - 🎯 **Goal Achievement**: Visual indicators for performance levels
    - 📈 **Trends & Analytics**: Weekly summaries and trend analysis
    - 🔄 **Real-time Sync**: Keep your data up to date with latest emails
    
    ## Supported Email Providers:
    - Custom domain email servers
    - Gmail (use app passwords)
    - Outlook/Hotmail
    - Yahoo Mail
    - And any IMAP/SMTP enabled email service
    """)
