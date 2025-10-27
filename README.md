# Daily Email Volume Dashboard

## Overview

The **Daily Email Volume Dashboard** is a Streamlit application that tracks and visualizes email sending performance across multiple accounts. It syncs with IMAP servers to count sent emails, compares against daily targets, and provides individual and team-level analytics with weekly summaries and performance trends.

## Purpose

Monitor daily email performance for individuals and teams by tracking sent email volumes, comparing against targets, identifying trends, and providing transparent productivity metrics to support coaching and resource allocation.

## Key Features

- **Multi-Account Management**: Track multiple email accounts with individual targets and credentials
- **IMAP Synchronization**: Incremental sync of Sent folders with checkpointing to avoid re-processing
- **Optional Password Encryption**: Securely store email passwords with encryption support
- **Internal Email Exclusion**: Automatically excludes emails to internal domain addresses
- **Weekend Filtering**: Excludes weekends from daily statistics and target calculations
- **Performance Level Indicators**: Visual color-coding (green/yellow/red) based on target achievement
- **Daily Bar Charts**: Interactive Plotly charts showing daily email volumes with performance levels
- **Weekly Summaries**: Aggregated weekly totals with trend analysis
- **Team View**: Combined dashboard showing all team members' performance
- **SQLite Storage**: Persistent database storing accounts, sent emails, and daily statistics
- **Incremental Updates**: Efficient syncing that only processes new emails since last sync

## Business Benefits

- **Transparent Productivity Tracking**: Clear visibility into daily email output aligned to targets
- **Trend Identification**: Spot patterns, bottlenecks, and performance issues early
- **Coaching Support**: Data-driven insights for individual coaching and development
- **Resource Allocation**: Identify workload distribution and capacity issues
- **Target Accountability**: Track progress toward daily and weekly email targets
- **Team Visibility**: Management overview of team performance and productivity

## Tech Stack

- **Python**: 3.11+
- **Framework**: Streamlit
- **Data Processing**: Pandas, NumPy
- **Visualization**: Plotly
- **Database**: SQLite (built-in)
- **Email Protocol**: IMAP for email synchronization

## Inputs

- **Email Account Credentials**: Username, password, IMAP server, port
  - Supports Gmail, Outlook, and other IMAP-enabled providers
- **Daily Targets**: Email volume targets per account
- **Internal Domain**: Domain to exclude from counts (e.g., @company.com)

## Outputs

- **SQLite Database**: `email_performance.db`
  - **accounts** table: Email account configurations and targets
  - **sent_emails** table: Individual sent email records with timestamps
  - **daily_stats** table: Aggregated daily statistics per account
- **Interactive Charts**: Plotly visualizations of daily and weekly performance
- **Performance Reports**: On-screen summaries and statistics

## How It Works

1. **Account Setup**: User adds email accounts with credentials, IMAP settings, and daily targets
2. **Password Storage**: Passwords optionally encrypted and stored in database
3. **IMAP Connection**: Application connects to IMAP server for each account
4. **Sent Folder Sync**: Fetches emails from Sent folder since last checkpoint
5. **Email Filtering**: Excludes internal domain emails and weekend sends
6. **Database Storage**: Stores individual email records with timestamps in SQLite
7. **Daily Aggregation**: Calculates daily email counts per account
8. **Performance Calculation**: Compares daily counts against targets to determine performance level
9. **Visualization**: Generates interactive charts showing daily bars color-coded by performance
10. **Weekly Summaries**: Aggregates daily data into weekly totals with trend indicators
11. **Team Dashboard**: Combines all accounts into unified team view

## Installation & Setup

### Prerequisites
- Python 3.11 or higher
- IMAP-enabled email accounts
- Email account credentials (app passwords for Gmail/Outlook)

### Installation Steps

1. **Navigate to Tool Directory**:
   ```bash
   cd daily_email_volume_dashboard
   ```

2. **Install Dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

3. **Run Application**:
   ```bash
   streamlit run email_dashboard.py
   ```

4. **Add Email Accounts**:
   - Navigate to "Account Management" in sidebar
   - Enter email credentials and IMAP settings
   - Set daily target for each account
   - Save account configuration

5. **Sync Emails**:
   - Click "Sync All Accounts" to fetch sent emails
   - Initial sync may take time depending on email volume
   - Subsequent syncs are incremental and faster

## Configuration

### Email Account Settings
- **Email Address**: Full email address (e.g., user@gmail.com)
- **Password**: Email password or app-specific password
- **IMAP Server**: Server address (e.g., imap.gmail.com)
- **IMAP Port**: Port number (typically 993 for SSL)
- **Daily Target**: Number of emails expected per day
- **Internal Domain**: Domain to exclude (e.g., company.com)

### Common IMAP Settings
- **Gmail**: imap.gmail.com, port 993 (requires app password)
- **Outlook**: outlook.office365.com, port 993
- **Yahoo**: imap.mail.yahoo.com, port 993

### Performance Levels
- **Green (Excellent)**: ≥ 100% of daily target
- **Yellow (Acceptable)**: 70-99% of daily target
- **Red (Below Target)**: < 70% of daily target

## Directory Structure

```
daily_email_volume_dashboard/
├── email_dashboard.py                   # Main Streamlit application
├── requirements.txt                      # Python dependencies
├── README.md                            # This documentation
└── email_performance.db                 # SQLite database (auto-created, gitignored)
```

## Usage Workflow

1. **Launch Application**: Run `streamlit run email_dashboard.py`
2. **Add Accounts**: Configure email accounts in Account Management section
3. **Set Targets**: Define daily email targets for each account
4. **Initial Sync**: Run first sync to fetch historical sent emails
5. **View Dashboard**: Check daily charts for individual performance
6. **Review Weekly**: Analyze weekly summaries and trends
7. **Team Overview**: Switch to team view for combined performance
8. **Daily Updates**: Sync daily to keep metrics current
9. **Coaching**: Use data to identify coaching opportunities

## Troubleshooting

### Connection Issues
- **Error**: "IMAP connection failed"
  - **Solution**: Verify IMAP server address and port
- **Error**: "Authentication failed"
  - **Solution**: Check username/password; enable app passwords for Gmail/Outlook
- **Error**: "Timeout during sync"
  - **Solution**: Check network connection and firewall settings

### Sync Issues
- **Error**: "Failed to fetch emails"
  - **Solution**: Verify Sent folder exists and is accessible
- **Error**: "Duplicate emails"
  - **Solution**: Database handles duplicates; no action needed
- **Warning**: "No new emails found"
  - **Solution**: Normal if no emails sent since last sync

### Database Issues
- **Error**: "Database locked"
  - **Solution**: Close other applications accessing the database
- **Error**: "Failed to write to database"
  - **Solution**: Check file permissions and disk space
- **Error**: "Corrupted database"
  - **Solution**: Delete `email_performance.db` and re-sync (loses history)

### Chart Issues
- **Error**: "No data to display"
  - **Solution**: Ensure accounts are synced and have sent emails
- **Error**: "Chart not rendering"
  - **Solution**: Refresh browser or restart Streamlit application

### Performance Issues
- **Slow Sync**: Large email volumes take time; consider date range filtering
- **High Memory Usage**: Syncing many accounts simultaneously; sync individually

## Best Practices

- **Daily Syncing**: Sync emails daily to maintain accurate metrics
- **App Passwords**: Use app-specific passwords instead of main account passwords
- **Target Setting**: Set realistic daily targets based on role and workload
- **Regular Review**: Check dashboard weekly for trends and coaching opportunities
- **Database Backup**: Periodically backup `email_performance.db` for historical data
- **Team Meetings**: Use team view during performance reviews and planning sessions

## Version Information

- **Version**: 1.0
- **Last Updated**: December 2024
- **Maintained By**: UIF Audit Team
- **License**: Proprietary
