import streamlit as st
import sqlite3
import imaplib
import email
from email.utils import parsedate_to_datetime, parseaddr
from datetime import datetime, date
import pandas as pd
from cryptography.fernet import Fernet
import base64
import hashlib
import re
from collections import defaultdict
import altair as alt
import plotly.express as px
import numpy as np
import socket
import ssl as pyssl

# --- IMAP helpers ---
def find_sent_folder(mail: imaplib.IMAP4_SSL):
    """Try to find a selectable Sent folder and return its name.
    Strategy:
    1) Try common names (with and without quotes) and verify select returns OK.
    2) Fallback: list all mailboxes and pick one with the \Sent flag or name containing 'Sent'.
    Returns: folder name string that can be passed to select(), or None if not found.
    """
    # Some servers require selecting INBOX first to leave AUTH state
    try:
        mail.select('INBOX')
    except Exception:
        pass
    candidates = ['[Gmail]/Sent Mail', 'Sent', 'Sent Items', 'Sent Messages', 'INBOX.Sent']
    for name in candidates:
        try:
            typ, _ = mail.select(name)
            if typ == 'OK':
                return name
        except Exception:
            continue
    # Fallback: discover from LIST
    try:
        typ, boxes = mail.list()
        if typ == 'OK' and boxes:
            for raw in boxes:
                # raw is bytes like: b'(\\HasNoChildren \\Sent) "/" "Sent Items"'
                line = raw.decode(errors='ignore') if isinstance(raw, (bytes, bytearray)) else str(raw)
                lower = line.lower()
                # Prefer folder flagged as \Sent
                if "\\sent" in lower or '"sent"' in lower or '"sent items"' in lower or ' sent ' in lower:
                    # Extract the last quoted part as folder name if present
                    # e.g., ... "Sent Items"
                    start = line.rfind('"')
                    if start != -1:
                        # find the opening quote
                        prev = line.rfind('"', 0, start)
                        if prev != -1:
                            folder = line[prev+1:start]  # strip surrounding quotes
                            typ2, _ = mail.select(folder)
                            if typ2 == 'OK':
                                return folder
            # As a last attempt, try selecting INBOX.Sent
            typ3, _ = mail.select('INBOX.Sent')
            if typ3 == 'OK':
                return 'INBOX.Sent'
    except Exception:
        pass
    return None

# --- UI helpers ---
def email_to_display(email_addr: str) -> str:
    """Convert an email like 'john.doe@example.com' to a display name like 'John Doe'.
    If no separators, just title-case the local part.
    """
    local = (email_addr or "").split('@')[0]
    local = re.sub(r'[._-]+', ' ', local).strip()
    return local.title() if local else email_addr

# Encryption key generation (store this securely in production)
def get_encryption_key():
    # In production, store this key securely (e.g., environment variable)
    # For now, generate a consistent key based on a secret
    secret = "your-secret-key-change-this-in-production"
    key = base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest())
    return key

def encrypt_password(password):
    f = Fernet(get_encryption_key())
    return f.encrypt(password.encode()).decode()

def decrypt_password(encrypted_password):
    f = Fernet(get_encryption_key())
    return f.decrypt(encrypted_password.encode()).decode()

# Database setup
def init_db():
    conn = sqlite3.connect('email_monitor.db')
    c = conn.cursor()
    
    # Accounts table
    c.execute('''CREATE TABLE IF NOT EXISTS accounts
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  email TEXT UNIQUE,
                  password TEXT,
                  imap_server TEXT,
                  last_sync TEXT)''')
    # Ensure schema has newer columns (imap_port, security_mode)
    c.execute("PRAGMA table_info(accounts)")
    cols = [row[1] for row in c.fetchall()]
    if 'imap_port' not in cols:
        try:
            c.execute("ALTER TABLE accounts ADD COLUMN imap_port INTEGER DEFAULT 993")
        except Exception:
            pass
    if 'security_mode' not in cols:
        try:
            c.execute("ALTER TABLE accounts ADD COLUMN security_mode TEXT DEFAULT 'SSL'")
        except Exception:
            pass
    
    # Sent emails table
    c.execute('''CREATE TABLE IF NOT EXISTS sent_emails
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  account_email TEXT,
                  sent_date DATE,
                  recipient_count INTEGER,
                  message_id TEXT UNIQUE,
                  FOREIGN KEY (account_email) REFERENCES accounts(email))''')
    
    conn.commit()
    conn.close()

def test_imap_connection(email_addr, password, imap_server, imap_port=993, security_mode='SSL'):
    """Test IMAP connectivity/auth and find a selectable Sent folder.
    security_mode: 'SSL' | 'STARTTLS' | 'PLAIN'
    """
    # Quick DNS + TCP connectivity diagnostics
    try:
        addr = socket.gethostbyname(imap_server)
    except Exception as e:
        return False, f"DNS resolution failed for {imap_server}: {type(e).__name__}: {e}", None
    try:
        with socket.create_connection((imap_server, imap_port), timeout=10) as s:
            if security_mode == 'SSL':
                ctx = pyssl.create_default_context()
                with ctx.wrap_socket(s, server_hostname=imap_server):
                    pass
    except Exception as e:
        return False, f"TCP/SSL connection failed to {imap_server}:{imap_port} ({security_mode}): {type(e).__name__}: {e}", None

    try:
        if security_mode == 'SSL':
            mail = imaplib.IMAP4_SSL(imap_server, imap_port)
        else:
            mail = imaplib.IMAP4(imap_server, imap_port)
            if security_mode == 'STARTTLS':
                mail.starttls()
        mail.login(email_addr, password)
        # Select INBOX to ensure server transitions out of AUTH state
        try:
            mail.select('INBOX')
        except Exception:
            pass
        # Try to find sent folder and ensure it's selectable
        sent_folder = find_sent_folder(mail)
        mail.logout()
        if sent_folder:
            return True, f"Connected successfully! Sent folder: {sent_folder}", sent_folder
        else:
            return True, "Connected but couldn't find Sent folder. Will use default.", None
    except Exception as e:
        return False, f"Connection failed: {str(e)}", None

def add_account(email_addr, password, imap_server, imap_port=993, security_mode='SSL'):
    # Test connection first
    success, message, sent_folder = test_imap_connection(email_addr, password, imap_server, imap_port, security_mode)
    
    if not success:
        return False, message
    
    conn = sqlite3.connect('email_monitor.db')
    c = conn.cursor()
    try:
        encrypted_pass = encrypt_password(password)
        c.execute("INSERT INTO accounts (email, password, imap_server, last_sync, imap_port, security_mode) VALUES (?, ?, ?, ?, ?, ?)",
                  (email_addr, encrypted_pass, imap_server, '', imap_port, security_mode))
        new_id = c.lastrowid
        conn.commit()
        # Immediately perform a full initial sync so data shows across all visuals
        success_sync, msg_sync = sync_account(new_id)
        combined = f"Account added successfully! {message} | Initial sync: {msg_sync}"
        return success_sync, combined
    except sqlite3.IntegrityError:
        return False, "Account already exists"
    finally:
        conn.close()

def get_accounts():
    conn = sqlite3.connect('email_monitor.db')
    df = pd.read_sql_query("SELECT id, email, imap_server, last_sync FROM accounts", conn)
    conn.close()
    return df

def delete_account(account_id):
    conn = sqlite3.connect('email_monitor.db')
    c = conn.cursor()
    c.execute("SELECT email FROM accounts WHERE id = ?", (account_id,))
    result = c.fetchone()
    if result:
        email_addr = result[0]
        c.execute("DELETE FROM sent_emails WHERE account_email = ?", (email_addr,))
        c.execute("DELETE FROM accounts WHERE id = ?", (account_id,))
        conn.commit()
    conn.close()

def sync_account(account_id):
    conn = sqlite3.connect('email_monitor.db')
    c = conn.cursor()
    c.execute("SELECT email, password, imap_server, last_sync, COALESCE(imap_port, 993), COALESCE(security_mode, 'SSL') FROM accounts WHERE id = ?", (account_id,))
    result = c.fetchone()
    
    if not result:
        conn.close()
        return False, "Account not found"
    
    email_addr, encrypted_password, imap_server, last_sync, imap_port, security_mode = result
    
    try:
        # Decrypt password
        password = decrypt_password(encrypted_password)
        
        # Connect to IMAP
        if security_mode == 'SSL':
            mail = imaplib.IMAP4_SSL(imap_server, int(imap_port))
        else:
            mail = imaplib.IMAP4(imap_server, int(imap_port))
            if security_mode == 'STARTTLS':
                mail.starttls()
        mail.login(email_addr, password)
        
        # Select Sent folder reliably
        sent_folder = find_sent_folder(mail)
        if not sent_folder:
            mail.logout()
            conn.close()
            return False, "Could not find Sent folder"
        # Ensure mailbox is selected (state SELECTED) before SEARCH
        typ_select, _ = mail.select(sent_folder, readonly=True)
        if typ_select != 'OK':
            mail.logout()
            conn.close()
            return False, f"Unable to select Sent folder: {sent_folder}"
        
        # Quick sanity check: ensure we can run a simple ALL search in SELECTED state
        typ_all, _ = mail.search(None, 'ALL')
        if typ_all != 'OK':
            mail.logout()
            conn.close()
            return False, "Server did not accept SEARCH ALL after selecting Sent folder (state issue)."
        
        # Search for emails since last sync
        if last_sync:
            search_date = datetime.fromisoformat(last_sync).strftime("%d-%b-%Y")
            typ_search, message_ids = mail.search(None, 'SINCE', search_date)
        else:
            # First sync - fetch ALL from Sent folder as requested
            typ_search, message_ids = mail.search(None, 'ALL')
        if typ_search != 'OK':
            mail.logout()
            conn.close()
            return False, f"SEARCH failed after selecting Sent folder '{sent_folder}'. The server may not support the SINCE criteria or maintains AUTH state."
        
        ids = message_ids[0].split()
        
        if not ids:
            mail.logout()
            c.execute("UPDATE accounts SET last_sync = ? WHERE id = ?", 
                     (datetime.now().isoformat(), account_id))
            conn.commit()
            conn.close()
            return True, f"No new emails found for {email_addr}"
        
        emails_processed = 0
        # Process emails
        for msg_id in ids:
            try:
                _, msg_data = mail.fetch(msg_id, '(RFC822)')
                email_body = msg_data[0][1]
                email_message = email.message_from_bytes(email_body)
                
                # Get message ID
                message_id = email_message.get('Message-ID', '')
                
                # Get sent date
                date_str = email_message.get('Date')
                if date_str:
                    sent_datetime = parsedate_to_datetime(date_str)
                    sent_date = sent_datetime.date()
                else:
                    continue
                
                # Ensure this message was SENT BY the account (From header matches)
                from_header = email_message.get('From', '')
                from_addr = parseaddr(from_header)[1].lower()
                if not from_addr or from_addr != (email_addr or '').lower():
                    # Skip messages not sent by this account
                    continue
                
                # Count recipients
                recipients = []
                for field in ['To', 'Cc', 'Bcc']:
                    if email_message.get(field):
                        recipients.extend([r.strip() for r in email_message.get(field).split(',')])
                
                recipient_count = len(set(recipients))
                
                # Insert into database
                try:
                    c.execute("""INSERT INTO sent_emails 
                                (account_email, sent_date, recipient_count, message_id) 
                                VALUES (?, ?, ?, ?)""",
                             (email_addr, sent_date, recipient_count, message_id))
                    emails_processed += 1
                except sqlite3.IntegrityError:
                    # Email already exists, skip
                    pass
            except Exception as e:
                continue
        
        # Update last sync time
        c.execute("UPDATE accounts SET last_sync = ? WHERE id = ?", 
                 (datetime.now().isoformat(), account_id))
        
        conn.commit()
        mail.logout()
        conn.close()
        return True, f"Synced {emails_processed} new emails for {email_addr}"
        
    except Exception as e:
        conn.close()
        return False, f"Error syncing {email_addr}: {str(e)}"

def sync_all_accounts():
    """Sync all accounts and return results"""
    accounts_df = get_accounts()
    results = []
    
    for idx, row in accounts_df.iterrows():
        success, message = sync_account(row['id'])
        results.append({
            'email': row['email'],
            'success': success,
            'message': message
        })
    
    return results

def get_email_stats(selected_date):
    conn = sqlite3.connect('email_monitor.db')
    query = """
        SELECT account_email, COUNT(*) as total_sent
        FROM sent_emails
        WHERE sent_date = ?
        GROUP BY account_email
        ORDER BY total_sent DESC
    """
    df = pd.read_sql_query(query, conn, params=(selected_date,))
    conn.close()
    return df

# Initialize database
init_db()

# Streamlit UI
st.set_page_config(page_title="Email Monitor", page_icon="📧", layout="wide")
st.title("📧 Email Monitoring Dashboard")

# Sidebar for account management
with st.sidebar:
    st.header("Account Management")
    
    with st.expander("➕ Add New Account", expanded=False):
        email_input = st.text_input("Email Address", key="email_add")
        password_input = st.text_input("Password", type="password", key="pass_add", 
                                       help="Password will be encrypted and stored securely")
        
        # Common IMAP servers
        imap_options = {
            "Gmail": ("imap.gmail.com", 993, "SSL"),
            "Outlook/Office365": ("outlook.office365.com", 993, "SSL"),
            "Yahoo": ("imap.mail.yahoo.com", 993, "SSL"),
            "Custom": ("", 993, "SSL")
        }
        imap_choice = st.selectbox("IMAP Server", list(imap_options.keys()))
        default_server, default_port, default_sec = imap_options[imap_choice]
        if imap_choice == "Custom":
            imap_server = st.text_input("Custom IMAP Server", value=default_server)
        else:
            imap_server = default_server
            st.caption(f"Server: {imap_server}")

        colp1, colp2 = st.columns(2)
        with colp1:
            imap_port = st.number_input("IMAP Port", value=int(default_port), min_value=1, max_value=65535, step=1)
        with colp2:
            security_mode = st.selectbox("Security", options=["SSL", "STARTTLS", "PLAIN"], index=["SSL", "STARTTLS", "PLAIN"].index(default_sec))
        
        if st.button("Add Account", type="primary"):
            if email_input and password_input and imap_server:
                with st.spinner("Testing connection..."):
                    success, message = add_account(email_input, password_input, imap_server, int(imap_port), security_mode)
                    if success:
                        st.success(message)
                        st.balloons()
                    else:
                        st.error(message)
            else:
                st.error("Please fill all fields")
    
    st.divider()
    
    # Display existing accounts
    st.subheader("Managed Accounts")
    accounts_df = get_accounts()
    
    if not accounts_df.empty:
        for idx, row in accounts_df.iterrows():
            with st.container():
                col1, col2 = st.columns([3, 1])
                with col1:
                    st.text(f"📧 {row['email']}")
                    if row['last_sync']:
                        last_sync_dt = datetime.fromisoformat(row['last_sync'])
                        st.caption(f"Last sync: {last_sync_dt.strftime('%Y-%m-%d %H:%M')}")
                    else:
                        st.caption("⚠️ Never synced")
                
                with col2:
                    if st.button("🗑️", key=f"del_{row['id']}", help="Delete account"):
                        delete_account(row['id'])
                        st.rerun()
                
                st.divider()
    else:
        st.info("No accounts added yet")

# Main area
tab1, tab2 = st.tabs(["📊 Dashboard", "🔄 Sync Emails"])

with tab1:
    st.header("Email Statistics")
    
    col1, col2 = st.columns([2, 1])
    with col1:
        selected_date = st.date_input("Select Date", value=date.today())
    with col2:
        st.metric("Accounts Monitored", len(get_accounts()))
    
    stats_df = get_email_stats(selected_date)
    # Prepare display names from email local parts
    if not stats_df.empty:
        stats_df = stats_df.copy()
        stats_df['display_name'] = stats_df['account_email'].apply(email_to_display)
        st.subheader(f"Emails Sent on {selected_date}")
        
        # Display as color-coded bar chart with target line (30/day)
        bar = alt.Chart(stats_df).mark_bar().encode(
            x=alt.X('display_name:N', sort='-y', title='Employee'),
            y=alt.Y('total_sent:Q', title='Emails Sent'),
            color=alt.Color('total_sent:Q',
                            scale=alt.Scale(type='threshold', domain=[10, 20], range=['#ff4d4f', '#fa8c16', '#52c41a']),
                            title='Emails Sent'),
            tooltip=[
                alt.Tooltip('display_name:N', title='Employee'),
                alt.Tooltip('total_sent:Q', title='Emails Sent')
            ]
        )
        # Target line at 30
        target = alt.Chart(pd.DataFrame({'y':[30]})).mark_rule(color='#595959', strokeDash=[6,3]).encode(y='y:Q')
        st.altair_chart((bar + target).properties(height=350), use_container_width=True)
        
        # Display as table
        st.dataframe(
            stats_df[['display_name', 'total_sent']]
                .rename(columns={
                    'display_name': 'Employee',
                    'total_sent': 'Emails Sent'
                }),
            use_container_width=True,
            hide_index=True
        )
        
        # Summary
        total_sent = stats_df['total_sent'].sum()
        st.info(f"📨 Total emails sent across all employees: **{total_sent}**")
    else:
        st.info(f"No email data found for {selected_date}. Try syncing accounts first.")

    # Team-style heatmap using Plotly for contiguous cells
    st.subheader("Email Activity Heatmap")
    weeks = st.selectbox("Weeks to show", options=[1, 2, 3, 4, 6, 8, 12], index=1, help="Select how many weeks back to visualize")
    end_dt = pd.Timestamp.today().normalize().date()
    start_dt = (pd.Timestamp.today().normalize() - pd.Timedelta(days=weeks * 7 - 1)).date()

    conn = sqlite3.connect('email_monitor.db')
    heat_df = pd.read_sql_query(
        """
        SELECT account_email, sent_date, COUNT(*) as total_sent
        FROM sent_emails
        WHERE sent_date BETWEEN ? AND ?
        GROUP BY account_email, sent_date
        """,
        conn,
        params=(start_dt, end_dt)
    )
    conn.close()

    # Build full weekday date range and ensure all accounts present
    all_dates = pd.date_range(start=start_dt, end=end_dt, freq='D')
    all_dates = all_dates[all_dates.weekday < 5]
    accounts_df = get_accounts()
    accounts_list = accounts_df['email'].tolist() if not accounts_df.empty else []
    name_map = {e: email_to_display(e) for e in accounts_list}

    if not heat_df.empty and accounts_list and len(all_dates) > 0:
        heat_df['sent_date'] = pd.to_datetime(heat_df['sent_date']).dt.normalize()
        pivot = (heat_df
                 .pivot_table(index='account_email', columns='sent_date', values='total_sent', aggfunc='sum'))
        pivot = pivot.reindex(index=accounts_list, columns=sorted(all_dates)).fillna(0)
        z = pivot.values
        colorscale = [
            [0.0, '#FF0000'],
            [0.5, '#FFD54F'],
            [1.0, '#2E7D32']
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
        fig_heat.update_traces(text=np.vectorize(lambda v: str(int(v)))(z), texttemplate="%{text}", textfont_size=11)
        fig_heat.update_layout(
            title="Team Email Heatmap (Green at 30/day)",
            coloraxis_showscale=False,
            xaxis_title="Date",
            yaxis_title="Employee",
            height=320 + 22 * max(3, len(pivot.index)),
            margin=dict(l=10, r=10, t=40, b=10)
        )
        st.plotly_chart(fig_heat, use_container_width=True)
    else:
        st.info("No data available for heatmap. Sync accounts first.")

with tab2:
    st.header("Sync Email Accounts")
    
    accounts_df = get_accounts()
    
    if not accounts_df.empty:
        col1, col2 = st.columns([1, 1])
        
        with col1:
            if st.button("🔄 Sync All Accounts", type="primary", use_container_width=True):
                with st.spinner("Syncing all accounts..."):
                    results = sync_all_accounts()
                    
                    for result in results:
                        if result['success']:
                            st.success(f"✅ {result['email']}: {result['message']}")
                        else:
                            st.error(f"❌ {result['email']}: {result['message']}")
                    
                    st.rerun()
        
        with col2:
            st.caption("This will sync all accounts automatically")
        
        st.divider()
        
        # Individual sync options
        st.subheader("Sync Individual Accounts")
        
        for idx, row in accounts_df.iterrows():
            col1, col2 = st.columns([3, 1])
            
            with col1:
                st.text(f"📧 {row['email']}")
                if row['last_sync']:
                    last_sync_dt = datetime.fromisoformat(row['last_sync'])
                    st.caption(f"Last sync: {last_sync_dt.strftime('%Y-%m-%d %H:%M')}")
                else:
                    st.caption("Never synced")
            
            with col2:
                if st.button("Sync", key=f"sync_{row['id']}"):
                    with st.spinner(f"Syncing {row['email']}..."):
                        success, message = sync_account(row['id'])
                        if success:
                            st.success(message)
                            st.rerun()
                        else:
                            st.error(message)
    else:
        st.warning("⚠️ No accounts to sync. Add accounts in the sidebar first.")

st.divider()
st.caption("💡 **Tips:** For Gmail, enable IMAP and use an App Password. Passwords are encrypted and stored securely.")