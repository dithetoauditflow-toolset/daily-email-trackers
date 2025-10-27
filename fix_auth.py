import streamlit as st
import sqlite3
import hashlib
import secrets

def fix_authentication_issues():
    """Fix common authentication issues"""

    st.title("🔧 Authentication Fix Tool")

    st.warning("⚠️ This tool will help diagnose and fix authentication issues.")

    # 1. Check and fix email case sensitivity issues
    st.subheader("1. Email Case Sensitivity Check")

    if st.button("🔍 Check for Email Case Issues"):
        try:
            conn = sqlite3.connect('email_performance.db')
            cursor = conn.cursor()

            # Find accounts where email case might be an issue
            cursor.execute("SELECT email FROM email_accounts")
            accounts = cursor.fetchall()

            issues_found = []
            for (email,) in accounts:
                # Check if there are sent emails with different case
                cursor.execute("""
                    SELECT DISTINCT account_email FROM sent_emails
                    WHERE LOWER(account_email) = LOWER(?) AND account_email != ?
                """, (email, email))

                mismatched = cursor.fetchall()
                if mismatched:
                    issues_found.extend([(email, mismatch[0]) for mismatch in mismatched])

            if issues_found:
                st.error(f"❌ Found {len(issues_found)} email case mismatches:")
                for original, mismatched in issues_found:
                    st.write(f"• Stored: `{original}` vs Found: `{mismatched}`")

                if st.button("🔧 Fix Email Case Issues"):
                    for original, mismatched in issues_found:
                        cursor.execute("""
                            UPDATE sent_emails
                            SET account_email = ?
                            WHERE account_email = ?
                        """, (original, mismatched))
                        conn.commit()
                    st.success("✅ Email case issues fixed!")
            else:
                st.success("✅ No email case issues found")

            conn.close()

        except Exception as e:
            st.error(f"❌ Error checking email cases: {e}")

    # 2. Check password hashing method
    st.subheader("2. Password Hashing Method")

    if st.button("🔍 Check Password Hashing"):
        try:
            conn = sqlite3.connect('email_performance.db')
            cursor = conn.cursor()

            cursor.execute("SELECT email, password_hash FROM email_accounts WHERE password_hash IS NOT NULL")
            accounts = cursor.fetchall()

            if accounts:
                st.write("📋 Password Hash Analysis:")

                # Check hash lengths and patterns
                sha256_count = 0
                other_count = 0

                for email, hash_value in accounts:
                    if len(hash_value) == 64 and all(c in '0123456789abcdef' for c in hash_value):
                        sha256_count += 1
                        st.write(f"• {email}: ✅ SHA-256 (64 chars)")
                    else:
                        other_count += 1
                        st.write(f"• {email}: ⚠️ Unknown format ({len(hash_value)} chars)")

                st.write(f"\n**Summary:** {sha256_count} SHA-256 hashes, {other_count} other formats")

                if other_count > 0:
                    st.warning("⚠️ Found non-standard password hashes. Consider resetting passwords.")
            else:
                st.info("No password hashes found in database")

            conn.close()

        except Exception as e:
            st.error(f"❌ Error checking password hashing: {e}")

    # 3. Database integrity check
    st.subheader("3. Database Integrity Check")

    if st.button("🔍 Check Database Integrity"):
        try:
            conn = sqlite3.connect('email_performance.db')

            # Check for orphaned records
            cursor = conn.cursor()

            # Check for sent_emails without corresponding email_accounts
            cursor.execute("""
                SELECT COUNT(*) FROM sent_emails se
                LEFT JOIN email_accounts ea ON se.account_email = ea.email
                WHERE ea.email IS NULL
            """)
            orphaned_emails = cursor.fetchone()[0]

            # Check for daily_stats without corresponding email_accounts
            cursor.execute("""
                SELECT COUNT(*) FROM daily_stats ds
                LEFT JOIN email_accounts ea ON ds.account_email = ea.email
                WHERE ea.email IS NULL
            """)
            orphaned_stats = cursor.fetchone()[0]

            if orphaned_emails > 0 or orphaned_stats > 0:
                st.warning(f"⚠️ Found orphaned records: {orphaned_emails} emails, {orphaned_stats} stats")

                if st.button("🗑️ Clean Orphaned Records"):
                    cursor.execute("DELETE FROM sent_emails WHERE account_email NOT IN (SELECT email FROM email_accounts)")
                    cursor.execute("DELETE FROM daily_stats WHERE account_email NOT IN (SELECT email FROM email_accounts)")
                    conn.commit()
                    st.success("✅ Orphaned records cleaned!")
            else:
                st.success("✅ No orphaned records found")

            # Check for duplicate emails (case sensitivity issues)
            cursor.execute("""
                SELECT LOWER(email), COUNT(*) as count
                FROM email_accounts
                GROUP BY LOWER(email)
                HAVING COUNT(*) > 1
            """)
            duplicates = cursor.fetchall()

            if duplicates:
                st.error(f"❌ Found {len(duplicates)} case-duplicate emails:")
                for email_lower, count in duplicates:
                    st.write(f"• `{email_lower}` appears {count} times")

                if st.button("🔧 Fix Duplicate Emails"):
                    # Keep only the first occurrence of each email (case-insensitive)
                    cursor.execute("""
                        DELETE FROM email_accounts
                        WHERE id NOT IN (
                            SELECT MIN(id) FROM email_accounts
                            GROUP BY LOWER(email)
                        )
                    """)
                    conn.commit()
                    st.success("✅ Duplicate emails fixed!")
            else:
                st.success("✅ No duplicate emails found")

            conn.close()

        except Exception as e:
            st.error(f"❌ Error checking database integrity: {e}")

    # 4. Manual password reset (if needed)
    st.subheader("4. Manual Password Reset")

    st.warning("⚠️ Use this only if you need to reset a password manually.")

    reset_email = st.text_input("Email address to reset:")
    new_password = st.text_input("New password:", type="password")

    if st.button("🔑 Reset Password") and reset_email and new_password:
        try:
            conn = sqlite3.connect('email_performance.db')
            cursor = conn.cursor()

            # Hash the new password
            new_hash = hashlib.sha256(new_password.encode()).hexdigest()

            cursor.execute("""
                UPDATE email_accounts
                SET password_hash = ?
                WHERE email = ?
            """, (new_hash, reset_email.lower().strip()))

            if cursor.rowcount > 0:
                conn.commit()
                st.success(f"✅ Password reset for {reset_email}")

                # Also clear from session state if it exists
                if 'session_passwords' in st.session_state:
                    st.session_state.session_passwords.pop(reset_email.lower().strip(), None)
                    st.rerun()
            else:
                st.error(f"❌ Email {reset_email} not found in database")

            conn.close()

        except Exception as e:
            st.error(f"❌ Error resetting password: {e}")

    # 5. Test authentication flow
    st.subheader("5. Test Authentication Flow")

    test_email = st.text_input("Email to test:")
    test_password = st.text_input("Password to test:", type="password")

    if st.button("🧪 Test Authentication") and test_email and test_password:
        try:
            # Simulate the authentication flow
            normalized_email = test_email.strip().lower()
            test_hash = hashlib.sha256(test_password.encode()).hexdigest()

            conn = sqlite3.connect('email_performance.db')
            cursor = conn.cursor()

            cursor.execute("SELECT password_hash FROM email_accounts WHERE email = ?", (normalized_email,))
            result = cursor.fetchone()

            if result:
                stored_hash = result[0]

                if test_hash == stored_hash:
                    st.success(f"✅ Authentication successful for {test_email}")

                    # Show account details
                    cursor.execute("""
                        SELECT smtp_server, imap_server, smtp_port, imap_port
                        FROM email_accounts WHERE email = ?
                    """, (normalized_email,))
                    details = cursor.fetchone()

                    if details:
                        smtp_server, imap_server, smtp_port, imap_port = details
                        st.write("**Account Details:**")
                        st.write(f"• SMTP: {smtp_server}:{smtp_port}")
                        st.write(f"• IMAP: {imap_server}:{imap_port}")

                else:
                    st.error("❌ Password verification failed")
                    st.write(f"**Expected hash:** {stored_hash}")
                    st.write(f"**Provided hash:** {test_hash}")

            else:
                st.error(f"❌ Email {test_email} not found in database")

            conn.close()

        except Exception as e:
            st.error(f"❌ Authentication test failed: {e}")

if __name__ == "__main__":
    fix_authentication_issues()
