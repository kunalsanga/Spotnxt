import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from config import settings 

def send_otp_email(to_email: str, otp_code: str):
    """
    Sends the OTP to the user via Gmail SMTP.
    """
    
    # Check if credentials exist in .env
    if not settings.EMAIL_USER or not settings.EMAIL_PASSWORD:
        print("⚠️  Email credentials missing in .env. Printing to console instead.")
        print(f"🔑 OTP: {otp_code}")
        return

    try:
        # 1. Setup the Email Content
        msg = MIMEMultipart()
        msg['From'] = settings.EMAIL_USER
        msg['To'] = to_email
        msg['Subject'] = "Your SpotNxt Verification Code"

        body = f"Hello,\n\nYour verification code is: {otp_code}\n\nThis code expires in 10 minutes.\n\n- The SpotNxt Team"
        msg.attach(MIMEText(body, 'plain'))

        # 2. Connect to Gmail Server (Standard Port 587)
        server = smtplib.SMTP('smtp.gmail.com', 587)
        server.starttls() # Secure the connection
        
        # 3. Login and Send
        server.login(settings.EMAIL_USER, settings.EMAIL_PASSWORD)
        text = msg.as_string()
        server.sendmail(settings.EMAIL_USER, to_email, text)
        server.quit()
        
        print(f"✅ Real email sent successfully to {to_email}")

    except Exception as e:
        print(f"❌ Failed to send email: {e}")
        # Fallback: Print to console so you can still test if email fails
        print(f"🔑 (Fallback) OTP Code: {otp_code}")