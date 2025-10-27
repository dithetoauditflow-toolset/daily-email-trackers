import streamlit as st
import sqlite3
import hashlib

def debug_authentication_issue():
    """Debug function to check authentication issues"""

    st.title("🔍 Authentication Debug Tool")

    # Check if database exists and examine its contents
    try:
        conn = sqlite3.connect('email_performance.db')
        cursor = conn.cursor()

        # Check if email_accounts table exists and show contents
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='email_accounts'")
        if cursor.fetchone():
            st.subheader("📧 Email Accounts in Database:")

            # Show all accounts (without passwords)
            cursor.execute("SELECT email, display_name, created_at FROM email_accounts")
            accounts = cursor.fetchall()

            if accounts:
                for email, display_name, created_at in accounts:
                    st.write(f"**Email:** {email}")
                    st.write(f"**Display Name:** {display_name or 'Not set'}")
                    st.write(f"**Created:** {created_at}")

                    # Test password hash verification
                    test_email = email
                    test_password = st.text_input(f"Test password for {test_email}", type="password", key=f"pwd_{test_email}")

                    if test_password and st.button(f"Test Auth for {test_email}", key=f"test_{test_email}"):
                        # Get stored hash
                        cursor.execute("SELECT password_hash FROM email_accounts WHERE email = ?", (test_email,))
                        result = cursor.fetchone()

                        if result:
                            stored_hash = result[0]
                            test_hash = hashlib.sha256(test_password.encode()).hexdigest()

                            st.write(f"**Stored Hash:** {stored_hash}")
                            st.write(f"**Test Hash:** {test_hash}")
                            st.write(f"**Match:** {test_hash == stored_hash}")

                            if test_hash == stored_hash:
                                st.success("✅ Password verification successful!")
                            else:
                                st.error("❌ Password verification failed!")
                        else:
                            st.error("No stored hash found for this email")
            else:
                st.info("No accounts found in database")
        else:
            st.error("❌ email_accounts table not found!")

        # Check keyring availability
        st.subheader("🔑 Keyring Status")
        try:
            import keyring
            st.success("✅ Keyring library available")
            st.info("Keyring uses your OS credential storage (Windows Credential Manager, macOS Keychain, etc.)")
        except ImportError:
            st.warning("⚠️ Keyring library not available")

        # Test email normalization
        st.subheader("📧 Email Normalization Test")
        test_email_input = st.text_input("Enter email to test normalization:")
        if test_email_input:
            normalized = test_email_input.strip().lower()
            st.write(f"**Original:** {test_email_input}")
            st.write(f"**Normalized:** {normalized}")
            st.write(f"**Changed:** {test_email_input != normalized}")

        conn.close()

    except Exception as e:
        st.error(f"❌ Database error: {e}")

if __name__ == "__main__":
    debug_authentication_issue()
