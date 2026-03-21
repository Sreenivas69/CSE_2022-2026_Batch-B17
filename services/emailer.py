import smtplib
from email.message import EmailMessage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import config
import db


def send_mail(to_email, subject, body, html_body=None):
    """
    Send email with optional HTML formatting
    Args:
        to_email: Recipient email address
        subject: Email subject
        body: Plain text body
        html_body: Optional HTML formatted body
    """
    if html_body:
        # Create multipart message
        msg = MIMEMultipart('alternative')
        msg["From"] = config.MAIL_FROM
        msg["To"] = to_email
        msg["Subject"] = subject
        
        # Add both plain text and HTML versions
        part1 = MIMEText(body, 'plain')
        part2 = MIMEText(html_body, 'html')
        msg.attach(part1)
        msg.attach(part2)
    else:
        # Simple text email
        msg = EmailMessage()
        msg["From"] = config.MAIL_FROM
        msg["To"] = to_email
        msg["Subject"] = subject
        msg.set_content(body)

    with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT) as server:
        if config.SMTP_USER:
            server.starttls()
            server.login(config.SMTP_USER, config.SMTP_PASS)
        server.send_message(msg)


def send_assessment_results_email(test_id, score, fit_score, summary):
    """
    Send assessment test results email to candidate
    Args:
        test_id: Test ID
        score: Test score percentage
        fit_score: AI fit score percentage
        summary: AI-generated summary
    """
    try:
        # Get employee email
        test_row = db.query_one(
            "SELECT applications.employee_id, applications.job_id FROM tests JOIN applications ON applications.id = tests.application_id WHERE tests.id = ?",
            (test_id,)
        )
        if not test_row:
            print(f"Error: Test {test_id} not found")
            return
        
        test_dict = dict(test_row)
        employee_id = test_dict.get("employee_id")
        job_id = test_dict.get("job_id")
        
        employee_email = db.query_one("SELECT email FROM users WHERE id = ?", (employee_id,))
        job_title = db.query_one("SELECT title FROM jobs WHERE id = ?", (job_id,))
        
        if not employee_email or not job_title:
            print(f"Error: Missing email or job title for test {test_id}")
            return
        
        email_dict = dict(employee_email)
        job_dict = dict(job_title)
        candidate_name = db.query_one("SELECT name FROM users WHERE id = ?", (employee_id,))
        candidate_name_str = dict(candidate_name).get("name") if candidate_name else "Candidate"
        
        # Get questions summary
        questions_summary = db.query_all(
            "SELECT COUNT(*) as total, SUM(is_correct) as correct FROM test_questions WHERE test_id = ?",
            (test_id,)
        )
        q_summary = dict(questions_summary[0]) if questions_summary else {"total": 0, "correct": 0}
        
        # Plain text email body
        email_body = f"""Dear {candidate_name_str},

Congratulations on completing the assessment test for the position of {job_dict.get('title')}!

📊 ASSESSMENT RESULTS:

• Test Score: {score}%
• Correct Answers: {q_summary.get('correct', 0)} out of {q_summary.get('total', 0)} questions
• AI Fit Score: {fit_score}%

📝 SUMMARY:
{summary}

Your detailed results, including question-wise feedback, are available in your dashboard. You can review your performance and see the correct answers for each question.

Thank you for taking the time to complete this assessment. We will review your results and get back to you soon.

Best regards,
Recruitment Team"""
        
        # HTML email body
        html_body = f"""
<!DOCTYPE html>
<html>
<head>
    <style>
        body {{ font-family: Arial, sans-serif; line-height: 1.6; color: #333; }}
        .container {{ max-width: 600px; margin: 0 auto; padding: 20px; }}
        .header {{ background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); color: white; padding: 20px; border-radius: 8px 8px 0 0; }}
        .content {{ background: #f9f9f9; padding: 20px; border-radius: 0 0 8px 8px; }}
        .result-box {{ background: white; padding: 15px; border-radius: 8px; margin: 15px 0; border-left: 4px solid #667eea; }}
        .score {{ font-size: 32px; font-weight: bold; color: #667eea; }}
        .footer {{ margin-top: 20px; padding-top: 20px; border-top: 1px solid #ddd; color: #666; font-size: 12px; }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h2 style="margin: 0;">Assessment Test Results</h2>
        </div>
        <div class="content">
            <p>Dear {candidate_name_str},</p>
            <p>Congratulations on completing the assessment test for the position of <strong>{job_dict.get('title')}</strong>!</p>
            
            <div class="result-box">
                <h3 style="margin-top: 0; color: #667eea;">📊 Assessment Results</h3>
                <p><strong>Test Score:</strong> <span class="score">{score}%</span></p>
                <p><strong>Correct Answers:</strong> {q_summary.get('correct', 0)} out of {q_summary.get('total', 0)} questions</p>
                <p><strong>AI Fit Score:</strong> {fit_score}%</p>
            </div>
            
            <div class="result-box">
                <h3 style="margin-top: 0; color: #667eea;">📝 Summary</h3>
                <p>{summary}</p>
            </div>
            
            <p>Your detailed results, including question-wise feedback, are available in your dashboard. You can review your performance and see the correct answers for each question.</p>
            
            <p>Thank you for taking the time to complete this assessment. We will review your results and get back to you soon.</p>
            
            <div class="footer">
                <p>Best regards,<br>Recruitment Team</p>
            </div>
        </div>
    </div>
</body>
</html>"""
        
        # Send email
        send_mail(
            email_dict.get("email"),
            f"Assessment Test Results - {job_dict.get('title')}",
            email_body,
            html_body=html_body
        )
    except Exception as e:
        print(f"Error sending assessment results email: {e}")


def send_termination_email(test_id, reason="Policy violation"):
    """
    Send termination email to candidate when test is terminated
    Args:
        test_id: Test ID
        reason: Reason for termination
    """
    try:
        # Get employee email and job details
        test_row = db.query_one(
            "SELECT applications.employee_id, applications.job_id FROM tests JOIN applications ON applications.id = tests.application_id WHERE tests.id = ?",
            (test_id,)
        )
        if not test_row:
            print(f"Error: Test {test_id} not found")
            return
        
        test_dict = dict(test_row)
        employee_id = test_dict.get("employee_id")
        job_id = test_dict.get("job_id")
        
        employee_email = db.query_one("SELECT email FROM users WHERE id = ?", (employee_id,))
        job_title = db.query_one("SELECT title FROM jobs WHERE id = ?", (job_id,))
        
        if not employee_email or not job_title:
            print(f"Error: Missing email or job title for test {test_id}")
            return
        
        email_dict = dict(employee_email)
        job_dict = dict(job_title)
        candidate_name = db.query_one("SELECT name FROM users WHERE id = ?", (employee_id,))
        candidate_name_str = dict(candidate_name).get("name") if candidate_name else "Candidate"
        
        # Get violation details
        violations = db.query_all(
            "SELECT event_type, COUNT(*) as count FROM proctor_events WHERE test_id = ? AND event_type IN ('FACE_VIOLATION', 'TAB_SWITCH') GROUP BY event_type",
            (test_id,)
        )
        
        violation_details = []
        for v in violations:
            v_dict = dict(v)
            event_type = v_dict.get("event_type")
            count = v_dict.get("count", 0)
            if event_type == "FACE_VIOLATION":
                violation_details.append(f"Face detection violations: {count}")
            elif event_type == "TAB_SWITCH":
                violation_details.append(f"Tab switching violations: {count}")
        
        violation_text = "\n".join([f"• {v}" for v in violation_details]) if violation_details else "• Policy violation detected"
        
        # Plain text email body
        email_body = f"""Dear {candidate_name_str},

We regret to inform you that your assessment test for the position of {job_dict.get('title')} has been terminated due to policy violations.

❌ TEST TERMINATION NOTICE:

{reason}

VIOLATIONS DETECTED:
{violation_text}

IMPORTANT INFORMATION:
• Your test session has been ended
• Any answers submitted before termination have been saved
• The test cannot be resumed or restarted
• Please contact the recruitment team if you have any questions

If you believe this termination was made in error, please contact us immediately to discuss your case.

We understand this may be disappointing, and we appreciate your understanding of our assessment policies designed to ensure fairness for all candidates.

Best regards,
Recruitment Team"""
        
        # HTML email body
        html_body = f"""
<!DOCTYPE html>
<html>
<head>
    <style>
        body {{ font-family: Arial, sans-serif; line-height: 1.6; color: #333; }}
        .container {{ max-width: 600px; margin: 0 auto; padding: 20px; }}
        .header {{ background: linear-gradient(135deg, #d93025 0%, #c62828 100%); color: white; padding: 20px; border-radius: 8px 8px 0 0; }}
        .content {{ background: #f9f9f9; padding: 20px; border-radius: 0 0 8px 8px; }}
        .warning-box {{ background: #ffebee; padding: 15px; border-radius: 8px; margin: 15px 0; border-left: 4px solid #d93025; }}
        .violation-box {{ background: white; padding: 15px; border-radius: 8px; margin: 15px 0; border-left: 4px solid #e67e22; }}
        .info-box {{ background: #e3f2fd; padding: 15px; border-radius: 8px; margin: 15px 0; border-left: 4px solid #0f7bda; }}
        .footer {{ margin-top: 20px; padding-top: 20px; border-top: 1px solid #ddd; color: #666; font-size: 12px; }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h2 style="margin: 0;">⚠️ Assessment Test Terminated</h2>
        </div>
        <div class="content">
            <p>Dear {candidate_name_str},</p>
            <p>We regret to inform you that your assessment test for the position of <strong>{job_dict.get('title')}</strong> has been terminated due to policy violations.</p>
            
            <div class="warning-box">
                <h3 style="margin-top: 0; color: #d93025;">❌ Test Termination Notice</h3>
                <p><strong>Reason:</strong> {reason}</p>
            </div>
            
            <div class="violation-box">
                <h3 style="margin-top: 0; color: #e67e22;">🚫 Violations Detected</h3>
                <ul>
                    {''.join([f'<li>{v.replace("• ", "")}</li>' for v in violation_details]) if violation_details else '<li>Policy violation detected</li>'}
                </ul>
            </div>
            
            <div class="info-box">
                <h3 style="margin-top: 0; color: #0f7bda;">ℹ️ Important Information</h3>
                <ul>
                    <li>Your test session has been ended</li>
                    <li>Any answers submitted before termination have been saved</li>
                    <li>The test cannot be resumed or restarted</li>
                    <li>Please contact the recruitment team if you have any questions</li>
                </ul>
            </div>
            
            <p>If you believe this termination was made in error, please contact us immediately to discuss your case.</p>
            
            <p>We understand this may be disappointing, and we appreciate your understanding of our assessment policies designed to ensure fairness for all candidates.</p>
            
            <div class="footer">
                <p>Best regards,<br>Recruitment Team</p>
            </div>
        </div>
    </div>
</body>
</html>"""
        
        # Send email
        send_mail(
            email_dict.get("email"),
            f"Assessment Test Terminated - {job_dict.get('title')}",
            email_body,
            html_body=html_body
        )
    except Exception as e:
        print(f"Error sending termination email: {e}")






