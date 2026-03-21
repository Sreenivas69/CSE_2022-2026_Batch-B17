from flask import Blueprint, render_template, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash
import db
import os
import secrets
from datetime import datetime
from services.ai_client import compute_fit_score

bp = Blueprint("employee", __name__, url_prefix="/employee")


def require_employee():
    if session.get("role") != "EMPLOYEE":
        return redirect(url_for("login"))
    return None


@bp.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username")
        full_name = request.form.get("full_name")
        email = request.form.get("email")
        password = request.form.get("password")
        phone = request.form.get("mobile")
        
        # Check if user with same username, email, or phone is blocked
        blocked_user = db.query_one(
            "SELECT username, email, phone, status FROM users WHERE (username = ? OR email = ? OR phone = ?) AND status = 'BLOCKED'",
            (username, email, phone)
        )
        
        if blocked_user:
            blocked_dict = dict(blocked_user)
            flash("Registration failed. This account has been blocked. Please contact the administrator.")
            return render_template("employee/employee_register.html")
        
        # Check if username already exists (for active users)
        existing_user = db.query_one(
            "SELECT username FROM users WHERE username = ?",
            (username,)
        )
        
        if existing_user:
            flash("Registration failed. Username, email, or mobile number is already in use.")
            return render_template("employee/employee_register.html")
        
        hash_pw = generate_password_hash(password, method='pbkdf2:sha256')
        try:
            user_id = db.execute(
                "INSERT INTO users (role, username, email, password_hash, name, phone, status) VALUES ('EMPLOYEE', ?, ?, ?, ?, ?, 'ACTIVE')",
                (username, email, hash_pw, full_name, phone),
            )
            db.execute(
                "INSERT INTO employees (id) VALUES (?)",
                (user_id,),
            )
            flash("Registered. Please login.")
            return redirect(url_for("login"))
        except Exception:
            flash("Registration failed (email may be used).")
    return render_template("employee/employee_register.html")


def is_profile_incomplete(user_id):
    """Check if employee profile is incomplete (missing domain, experience, or skills)"""
    employee = db.query_one(
        "SELECT domain, experience, skills_text FROM employees WHERE id = ?",
        (user_id,)
    )
    if not employee:
        return True
    
    employee_dict = dict(employee)
    domain = employee_dict.get("domain", "").strip() if employee_dict.get("domain") else ""
    experience = employee_dict.get("experience", "").strip() if employee_dict.get("experience") else ""
    skills_text = employee_dict.get("skills_text", "").strip() if employee_dict.get("skills_text") else ""
    
    # Profile is incomplete if any of these fields are empty
    return not domain or not experience or not skills_text


def get_employee_stats(user_id):
    """Helper function to get all employee statistics"""
    total_apps = db.query_one("SELECT COUNT(*) as c FROM applications WHERE employee_id = ?", (user_id,))
    completed_tests = db.query_one(
        "SELECT COUNT(*) as c FROM tests JOIN applications ON applications.id = tests.application_id "
        "WHERE applications.employee_id = ? AND tests.status = 'COMPLETED'",
        (user_id,),
    )
    avg_score = db.query_one(
        "SELECT AVG(tests.score) as a FROM tests JOIN applications ON applications.id = tests.application_id "
        "WHERE applications.employee_id = ? AND tests.status = 'COMPLETED'",
        (user_id,),
    )
    best_score = db.query_one(
        "SELECT MAX(tests.score) as m FROM tests JOIN applications ON applications.id = tests.application_id "
        "WHERE applications.employee_id = ? AND tests.status = 'COMPLETED'",
        (user_id,),
    )
    shortlisted = db.query_one(
        "SELECT COUNT(*) as c FROM applications WHERE employee_id = ? AND status IN ('SHORTLISTED', 'SELECTED')",
        (user_id,),
    )
    selected = db.query_one(
        "SELECT COUNT(*) as c FROM applications WHERE employee_id = ? AND status = 'SELECTED'",
        (user_id,),
    )
    under_review = db.query_one(
        "SELECT COUNT(*) as c FROM applications WHERE employee_id = ? AND status = 'UNDER_REVIEW'",
        (user_id,),
    )
    rejected = db.query_one(
        "SELECT COUNT(*) as c FROM applications WHERE employee_id = ? AND status = 'REJECTED'",
        (user_id,),
    )
    avg_fit_score = db.query_one(
        "SELECT AVG(ai_fit_score) as a FROM applications WHERE employee_id = ? AND ai_fit_score IS NOT NULL",
        (user_id,),
    )
    status_breakdown = db.query_all(
        "SELECT status, COUNT(*) as count FROM applications WHERE employee_id = ? GROUP BY status",
        (user_id,),
    )
    # Get recent completed tests - avoid duplicates by grouping by test.id
    recent_tests_raw = db.query_all(
        """SELECT tests.id, tests.score, tests.created_at, jobs.title, interviews.id as interview_id 
           FROM tests 
           JOIN applications ON applications.id = tests.application_id 
           JOIN jobs ON jobs.id = applications.job_id 
           LEFT JOIN interviews ON interviews.application_id = applications.id 
           WHERE applications.employee_id = ? AND tests.status = 'COMPLETED' AND interviews.id IS NOT NULL 
           GROUP BY tests.id
           ORDER BY tests.created_at DESC LIMIT 5""",
        (user_id,),
    )
    
    # Convert to list of dicts and deduplicate by test.id
    seen_test_ids = set()
    recent_tests = []
    for test in recent_tests_raw:
        test_dict = dict(test)
        test_id = test_dict.get("id")
        if test_id and test_id not in seen_test_ids:
            seen_test_ids.add(test_id)
            recent_tests.append(test_dict)
    return {
        "total_apps": total_apps["c"] if total_apps else 0,
        "completed_tests": completed_tests["c"] if completed_tests else 0,
        "avg_score": round(avg_score["a"], 1) if avg_score and avg_score["a"] is not None else 0,
        "best_score": best_score["m"] if best_score and best_score["m"] is not None else 0,
        "shortlisted": shortlisted["c"] if shortlisted else 0,
        "selected": selected["c"] if selected else 0,
        "under_review": under_review["c"] if under_review else 0,
        "rejected": rejected["c"] if rejected else 0,
        "avg_fit_score": round(avg_fit_score["a"], 1) if avg_fit_score and avg_fit_score["a"] is not None else 0,
        "status_breakdown": status_breakdown,
        "recent_tests": recent_tests,
    }


@bp.route("/dashboard")
def dashboard():
    """Redirect to overview page"""
    return redirect(url_for("employee.overview"))


@bp.route("/overview")
def overview():
    guard = require_employee()
    if guard:
        return guard
    user_id = session["user_id"]
    stats = get_employee_stats(user_id)
    
    # Check if profile is incomplete
    profile_incomplete = is_profile_incomplete(user_id)
    
    # Get upcoming interviews
    upcoming_interviews = db.query_all(
        "SELECT interviews.*, jobs.title, employers.company_name "
        "FROM interviews JOIN applications ON applications.id = interviews.application_id "
        "JOIN jobs ON jobs.id = applications.job_id "
        "JOIN employers ON employers.id = jobs.employer_id "
        "WHERE applications.employee_id = ? AND interviews.status = 'SCHEDULED' "
        "AND interviews.interview_date >= datetime('now') "
        "ORDER BY interviews.interview_date ASC LIMIT 5",
        (user_id,)
    )
    
    processed_interviews = [dict(interview) for interview in upcoming_interviews]
    
    return render_template("employee/overview.html", upcoming_interviews=processed_interviews, profile_incomplete=profile_incomplete, **stats)


@bp.route("/applications")
def applications():
    guard = require_employee()
    if guard:
        return guard
    user_id = session["user_id"]
    from datetime import datetime
    # Get applications - show one row per application (not per interview or test)
    # Use DISTINCT to avoid duplicates
    apps = db.query_all(
        "SELECT DISTINCT applications.id, applications.status, applications.applied_at, applications.ai_fit_score, "
        "jobs.title, employers.company_name, applications.job_id "
        "FROM applications JOIN jobs ON jobs.id = applications.job_id "
        "JOIN employers ON employers.id = jobs.employer_id "
        "WHERE applications.employee_id = ? ORDER BY applications.applied_at DESC",
        (user_id,),
    )
    
    # Process applications to add interview and test information
    processed_apps = []
    for app in apps:
        app_dict = dict(app)
        app_id = app_dict.get("id")
        
        # Get all interviews for this application, ordered by creation (newest first)
        interviews = db.query_all(
            "SELECT id, interview_date, interview_link, token, status, expiry_at, created_at "
            "FROM interviews WHERE application_id = ? ORDER BY created_at DESC",
            (app_id,)
        )
        
        # Get the latest interview (most recent) for display
        latest_interview = None
        if interviews:
            latest_interview = dict(interviews[0])
        
        # Get the latest test score across all interviews for this application
        # This shows the best/most recent performance
        latest_test = db.query_one(
            "SELECT score, status, created_at FROM tests WHERE application_id = ? ORDER BY created_at DESC LIMIT 1",
            (app_id,)
        )
        
        test_score = None
        test_status = None
        interview_id = None
        interview_link = None
        
        if latest_interview:
            interview_id = latest_interview.get("id")
            interview_link = latest_interview.get("interview_link")
            interview_created = latest_interview.get("created_at")
            
            # Find the test associated with THIS latest interview
            if interview_created:
                # Get next interview's created_at to limit search
                next_interview = None
                if len(interviews) > 1:
                    next_interview = dict(interviews[1])
                
                if next_interview:
                    next_interview_created = next_interview.get("created_at")
                    test_row = db.query_one(
                        "SELECT score, status FROM tests WHERE application_id = ? AND created_at > ? AND created_at < ? ORDER BY created_at ASC LIMIT 1",
                        (app_id, interview_created, next_interview_created)
                    )
                else:
                    # This is the latest interview, get test created after it
                    test_row = db.query_one(
                        "SELECT score, status FROM tests WHERE application_id = ? AND created_at > ? ORDER BY created_at ASC LIMIT 1",
                        (app_id, interview_created)
                    )
                
                if test_row:
                    test_dict = dict(test_row)
                    test_score = test_dict.get("score")
                    test_status = test_dict.get("status")
        
        # If no test found for latest interview, use latest test score (for display purposes)
        if test_score is None and latest_test:
            test_dict = dict(latest_test)
            test_score = test_dict.get("score")
            # Only use this status if there's no interview or if it's the latest test
            if not latest_interview:
                test_status = test_dict.get("status")
        
        # Get proctoring_risk from the latest test
        proctoring_risk = None
        if latest_test:
            latest_test_with_risk = db.query_one(
                "SELECT proctoring_risk FROM tests WHERE application_id = ? ORDER BY created_at DESC LIMIT 1",
                (app_id,)
            )
            if latest_test_with_risk:
                proctoring_risk = dict(latest_test_with_risk).get("proctoring_risk")
        
        # Determine test link status based on latest interview
        app_dict["score"] = test_score  # Show latest/best score
        app_dict["test_status"] = test_status
        app_dict["interview_id"] = interview_id
        app_dict["proctoring_risk"] = proctoring_risk
        
        # Set test link and status based on latest interview
        if latest_interview:
            expiry_at = latest_interview.get("expiry_at")
            
            if interview_link:
                # Online assessment - use interview link
                app_dict["test_link"] = interview_link
                if expiry_at:
                    try:
                        expiry = datetime.fromisoformat(expiry_at) if "T" in expiry_at else datetime.strptime(expiry_at, "%Y-%m-%d %H:%M:%S")
                        if expiry < datetime.utcnow():
                            app_dict["test_link_status"] = "expired"
                        elif test_status == "TERMINATED":
                            app_dict["test_link_status"] = "terminated"
                        elif test_status == "COMPLETED":
                            app_dict["test_link_status"] = "completed"
                        elif test_status in ("NOT_STARTED", "IN_PROGRESS"):
                            app_dict["test_link_status"] = "active"
                        else:
                            # Interview scheduled but test not started yet
                            app_dict["test_link_status"] = "active"
                    except Exception:
                        app_dict["test_link_status"] = "active"
                else:
                    app_dict["test_link_status"] = "active"
            else:
                # Offline interview - no link
                app_dict["test_link_status"] = "offline"
        else:
            # No interview scheduled
            app_dict["test_link_status"] = "none"
        
        # Check if documents have been requested
        document_request = db.query_one(
            "SELECT * FROM document_requests WHERE application_id = ?",
            (app_id,)
        )
        app_dict["has_document_request"] = document_request is not None
        if document_request:
            request_dict = dict(document_request)
            app_dict["document_request_status"] = request_dict.get('status', 'PENDING')
            # Check if documents have been uploaded
            uploads = db.query_all(
                "SELECT COUNT(*) as count FROM document_uploads WHERE application_id = ?",
                (app_id,)
            )
            app_dict["documents_uploaded"] = uploads and dict(uploads[0]).get('count', 0) > 0
        
        processed_apps.append(app_dict)
    
    return render_template("employee/applications.html", applications=processed_apps)


@bp.route("/jobs")
def jobs():
    guard = require_employee()
    if guard:
        return guard
    user_id = session["user_id"]
    # Add status column if it doesn't exist
    try:
        db.execute("ALTER TABLE jobs ADD COLUMN status TEXT DEFAULT 'OPEN'")
    except:
        pass  # Column might already exist
    
    # Filter out closed jobs - only show OPEN jobs (or jobs without status, for backward compatibility)
    jobs_list = db.query_all(
        "SELECT jobs.*, employers.company_name, "
        "CASE WHEN applications.id IS NOT NULL THEN 1 ELSE 0 END as is_applied, "
        "applications.status as application_status "
        "FROM jobs "
        "JOIN employers ON jobs.employer_id = employers.id "
        "LEFT JOIN applications ON applications.job_id = jobs.id AND applications.employee_id = ? "
        "WHERE jobs.status IS NULL OR jobs.status != 'CLOSED' "
        "ORDER BY jobs.created_at DESC",
        (user_id,)
    )
    return render_template("employee/jobs.html", jobs=jobs_list)


@bp.route("/analytics")
def analytics():
    guard = require_employee()
    if guard:
        return guard
    user_id = session["user_id"]
    stats = get_employee_stats(user_id)
    return render_template("employee/analytics.html", **stats)


@bp.route("/profile", methods=["GET", "POST"])
def profile():
    guard = require_employee()
    if guard:
        return guard
    user_id = session["user_id"]
    
    if request.method == "POST":
        # Update profile
        name = request.form.get("name")
        email = request.form.get("email")
        phone = request.form.get("phone")
        domain = request.form.get("domain")
        experience = request.form.get("experience")
        skills_text = request.form.get("skills_text")
        
        try:
            # Update users table
            db.execute(
                "UPDATE users SET name = ?, email = ?, phone = ? WHERE id = ?",
                (name, email, phone, user_id)
            )
            # Update employees table
            db.execute(
                "UPDATE employees SET domain = ?, experience = ?, skills_text = ? WHERE id = ?",
                (domain, experience, skills_text, user_id)
            )
            flash("Profile updated successfully. Your profile is now complete!")
            return redirect(url_for("employee.overview"))
        except Exception as e:
            flash(f"Failed to update profile: {str(e)}")
    
    # Get current profile data
    user = db.query_one(
        "SELECT username, name, email, phone FROM users WHERE id = ?",
        (user_id,)
    )
    employee = db.query_one(
        "SELECT domain, experience, skills_text FROM employees WHERE id = ?",
        (user_id,)
    )
    
    # Convert Row objects to dicts for easier access
    user_dict = dict(user) if user else {}
    employee_dict = dict(employee) if employee else {}
    
    return render_template(
        "employee/profile.html",
        username=user_dict.get("username", ""),
        name=user_dict.get("name", ""),
        email=user_dict.get("email", ""),
        phone=user_dict.get("phone", ""),
        domain=employee_dict.get("domain", ""),
        experience=employee_dict.get("experience", ""),
        skills_text=employee_dict.get("skills_text", ""),
    )


@bp.route("/interviews")
def interviews():
    guard = require_employee()
    if guard:
        return guard
    user_id = session["user_id"]
    
    # Get all interviews for this employee
    interviews_list = db.query_all(
        "SELECT interviews.*, jobs.title, employers.company_name, applications.status as application_status "
        "FROM interviews JOIN applications ON applications.id = interviews.application_id "
        "JOIN jobs ON jobs.id = applications.job_id "
        "JOIN employers ON employers.id = jobs.employer_id "
        "WHERE applications.employee_id = ? ORDER BY interviews.interview_date DESC",
        (user_id,)
    )
    
    # Convert Row objects to dictionaries
    processed_interviews = []
    for interview in interviews_list:
        interview_dict = dict(interview)
        processed_interviews.append(interview_dict)
    
    return render_template("employee/interviews.html", interviews=processed_interviews)


@bp.route("/interviews/<token>")
def interview_view(token):
    guard = require_employee()
    if guard:
        return guard
    user_id = session["user_id"]
    from datetime import datetime
    
    # Get interview details
    interview_row = db.query_one(
        "SELECT interviews.*, jobs.title, employers.company_name, applications.employee_id "
        "FROM interviews JOIN applications ON applications.id = interviews.application_id "
        "JOIN jobs ON jobs.id = applications.job_id "
        "JOIN employers ON employers.id = jobs.employer_id "
        "WHERE interviews.token = ?",
        (token,)
    )
    
    if not interview_row:
        flash("Assessment test not found.")
        return redirect(url_for("employee.interviews"))
    
    interview_dict = dict(interview_row)
    
    # Verify this assessment test belongs to the logged-in employee
    if interview_dict.get("employee_id") != user_id:
        flash("You don't have access to this assessment test.")
        return redirect(url_for("employee.interviews"))
    
    # Check if assessment test link has expired
    is_expired = False
    if interview_dict.get("expiry_at"):
        try:
            # Handle both ISO format and SQLite datetime format
            expiry_str = interview_dict["expiry_at"]
            if "T" in expiry_str:
                expiry_dt = datetime.fromisoformat(expiry_str.replace("Z", "+00:00"))
            else:
                expiry_dt = datetime.strptime(expiry_str, "%Y-%m-%d %H:%M:%S")
            if expiry_dt < datetime.utcnow():
                is_expired = True
                flash("This assessment test link has expired. Please contact the employer for a new link.")
        except Exception as e:
            # If parsing fails, log but don't block access
            pass
    
    # Get test results and feedback if interview is completed
    test_results = None
    test_feedback = None
    application_id = interview_dict.get("application_id")
    
    if interview_dict.get("status") == "COMPLETED":
        # Get test details
        test_row = db.query_one(
            "SELECT tests.* FROM tests JOIN applications ON applications.id = tests.application_id "
            "WHERE applications.id = ? ORDER BY tests.created_at DESC LIMIT 1",
            (application_id,)
        )
        
        if test_row:
            test_dict = dict(test_row)
            test_id = test_dict.get("id")
            
            # Get all questions with answers
            questions = db.query_all(
                """SELECT test_questions.id as test_question_id, test_questions.selected_option, 
                   test_questions.is_correct, test_questions.feedback,
                   questions.id as question_id, questions.question_text, questions.option_a, 
                   questions.option_b, questions.option_c, questions.option_d, 
                   questions.correct_option, questions.difficulty
                   FROM test_questions 
                   JOIN questions ON questions.id = test_questions.question_id 
                   WHERE test_questions.test_id = ? 
                   ORDER BY test_questions.id""",
                (test_id,)
            )
            
            questions_list = [dict(q) for q in questions]
            
            # Get overall feedback
            feedback_row = db.query_one(
                "SELECT * FROM test_feedback WHERE test_id = ?",
                (test_id,)
            )
            test_feedback = dict(feedback_row) if feedback_row else None
            
            # Get AI summary
            ai_report = db.query_one(
                "SELECT * FROM ai_reports WHERE application_id = ? ORDER BY created_at DESC LIMIT 1",
                (application_id,)
            )
            ai_summary = dict(ai_report).get("summary_text") if ai_report else None
            
            test_results = {
                "score": test_dict.get("score"),
                "total_questions": len(questions_list),
                "correct_answers": sum(1 for q in questions_list if q.get("is_correct") == 1),
                "questions": questions_list,
                "ai_summary": ai_summary
            }
    
    return render_template(
        "employee/interview_view.html", 
        interview=interview_dict, 
        is_expired=is_expired,
        test_results=test_results,
        test_feedback=test_feedback
    )


@bp.route("/jobs/<int:job_id>")
def job_detail(job_id):
    """View job details"""
    guard = require_employee()
    if guard:
        return guard
    user_id = session["user_id"]
    
    # Add status column if it doesn't exist
    try:
        db.execute("ALTER TABLE jobs ADD COLUMN status TEXT DEFAULT 'OPEN'")
    except:
        pass  # Column might already exist
    
    # Get job details with employer info
    job = db.query_one(
        """SELECT jobs.*, employers.company_name, employers.website, employers.address
           FROM jobs JOIN employers ON employers.id = jobs.employer_id
           WHERE jobs.id = ?""",
        (job_id,)
    )
    
    if not job:
        flash("Job not found.")
        return redirect(url_for("employee.jobs"))
    
    job_dict = dict(job)
    
    # Check if job is closed
    if job_dict.get("status") == "CLOSED":
        flash("This job posting has been closed and is no longer accepting applications.")
        return redirect(url_for("employee.jobs"))
    
    # Check if already applied
    existing = db.query_one(
        "SELECT id, status FROM applications WHERE job_id = ? AND employee_id = ?",
        (job_id, user_id)
    )
    is_applied = existing is not None
    application_status = dict(existing).get("status") if existing else None
    
    return render_template("employee/job_detail.html", job=job_dict, is_applied=is_applied, application_status=application_status)


@bp.route("/jobs/<int:job_id>/apply", methods=["GET", "POST"])
def apply_job(job_id):
    """Apply to job with required details"""
    guard = require_employee()
    if guard:
        return guard
    employee_id = session["user_id"]
    
    # Add status column if it doesn't exist
    try:
        db.execute("ALTER TABLE jobs ADD COLUMN status TEXT DEFAULT 'OPEN'")
    except:
        pass  # Column might already exist
    
    # Get job details
    job = db.query_one("SELECT * FROM jobs WHERE id = ?", (job_id,))
    if not job:
        flash("Job not found.")
        return redirect(url_for("employee.jobs"))
    
    job_dict = dict(job)
    
    # Check if job is closed
    if job_dict.get("status") == "CLOSED":
        flash("This job posting has been closed and is no longer accepting applications.")
        return redirect(url_for("employee.jobs"))
    
    # Check if already applied
    existing = db.query_one(
        "SELECT id FROM applications WHERE job_id = ? AND employee_id = ?",
        (job_id, employee_id)
    )
    if existing:
        flash("You have already applied for this job.")
        return redirect(url_for("employee.job_detail", job_id=job_id))
    
    if request.method == "POST":
        # Get application details from form
        application_experience = request.form.get("application_experience", "").strip()
        application_skills = request.form.get("application_skills", "").strip()
        application_location = request.form.get("application_location", "").strip()
        application_education = request.form.get("application_education", "").strip()
        application_cover_letter = request.form.get("application_cover_letter", "").strip()
        
        # Handle resume file upload
        resume_file = request.files.get("application_resume")
        application_resume_path = None
        
        if resume_file and resume_file.filename:
            # Validate file type
            allowed_extensions = {'.pdf', '.doc', '.docx'}
            file_ext = os.path.splitext(resume_file.filename)[1].lower()
            if file_ext not in allowed_extensions:
                flash("Invalid file type. Please upload a PDF, DOC, or DOCX file.")
                return render_template("employee/apply_job.html", job=job_dict)
            
            # Validate file size (max 5MB)
            resume_file.seek(0, os.SEEK_END)
            file_size = resume_file.tell()
            resume_file.seek(0)
            if file_size > 5 * 1024 * 1024:  # 5MB
                flash("File size exceeds 5MB limit. Please upload a smaller file.")
                return render_template("employee/apply_job.html", job=job_dict)
            
            # Create uploads directory if it doesn't exist
            uploads_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "uploads", "resumes")
            os.makedirs(uploads_dir, exist_ok=True)
            
            # Generate unique filename
            unique_filename = f"{employee_id}_{job_id}_{secrets.token_hex(8)}{file_ext}"
            resume_path = os.path.join(uploads_dir, unique_filename)
            
            # Save file
            resume_file.save(resume_path)
            application_resume_path = os.path.join("uploads", "resumes", unique_filename)
        
        # Validate required fields
        if not application_experience or not application_skills or not application_location or not application_resume_path:
            flash("Please fill in all required fields (Experience, Skills, Location, Resume).")
            return render_template("employee/apply_job.html", job=job_dict)
        
        # Get employee profile data for AI calculations
        employee_profile = db.query_one(
            "SELECT employees.skills_text, employees.experience, employees.domain FROM employees WHERE id = ?",
            (employee_id,)
        )
        
        employee_dict = dict(employee_profile) if employee_profile else {}
        
        # Use application skills if provided, otherwise use profile skills
        skills_text = application_skills if application_skills else (employee_dict.get("skills_text") or "")
        job_description = (job_dict.get("description") or "") + " " + (job_dict.get("required_technical_skills") or job_dict.get("required_skills") or "")
        fit_score, fit_summary = compute_fit_score(skills_text, job_description, test_score=None)
        
        # Create application with all details
        app_id = db.execute(
            """INSERT INTO applications (job_id, employee_id, status, ai_fit_score, ai_summary,
               application_experience, application_skills, application_location, application_education, application_cover_letter, application_resume_path)
               VALUES (?, ?, 'APPLIED', ?, ?, ?, ?, ?, ?, ?, ?)""",
            (job_id, employee_id, fit_score, fit_summary, application_experience, application_skills,
             application_location, application_education, application_cover_letter, application_resume_path)
        )
        
        flash("Application submitted successfully! The employer will review your application.")
        return redirect(url_for("employee.job_detail", job_id=job_id))
    
    # Get employee profile to pre-fill form
    employee_profile = db.query_one(
        "SELECT employees.experience, employees.skills_text, employees.domain FROM employees WHERE id = ?",
        (employee_id,)
    )
    employee_dict = dict(employee_profile) if employee_profile else {}
    
    return render_template("employee/apply_job.html", job=job_dict, employee=employee_dict)


@bp.route("/offers/<int:app_id>/view")
def view_offer(app_id):
    """View offer details"""
    guard = require_employee()
    if guard:
        return guard
    user_id = session["user_id"]
    
    # Get application with offer details
    app_row = db.query_one(
        """SELECT applications.*, jobs.title, jobs.description, employers.company_name, 
           users.name as candidate_name, users.email
           FROM applications 
           JOIN jobs ON jobs.id = applications.job_id
           JOIN employers ON employers.id = jobs.employer_id
           JOIN users ON users.id = applications.employee_id
           WHERE applications.id = ? AND applications.employee_id = ?""",
        (app_id, user_id)
    )
    
    if not app_row:
        flash("Offer not found.")
        return redirect(url_for("employee.applications"))
    
    app_dict = dict(app_row)
    
    # Check if offer is sent
    if app_dict.get("status") != "OFFER_SENT":
        flash("No offer available for this application.")
        return redirect(url_for("employee.applications"))
    
    return render_template("employee/view_offer.html", application=app_dict)


@bp.route("/offers/<int:app_id>/accept", methods=["GET", "POST"])
def accept_offer(app_id):
    """Accept job offer"""
    guard = require_employee()
    if guard:
        return guard
    user_id = session["user_id"]
    
    # Get application details
    app_row = db.query_one(
        """SELECT applications.*, jobs.title, employers.company_name, 
           users.name as candidate_name, users.email,
           employers.id as employer_id
           FROM applications 
           JOIN jobs ON jobs.id = applications.job_id
           JOIN employers ON employers.id = jobs.employer_id
           JOIN users ON users.id = applications.employee_id
           WHERE applications.id = ? AND applications.employee_id = ?""",
        (app_id, user_id)
    )
    
    if not app_row:
        flash("Offer not found.")
        return redirect(url_for("employee.applications"))
    
    app_dict = dict(app_row)
    
    # Check if offer is sent
    if app_dict.get("status") != "OFFER_SENT":
        flash("No offer available for this application.")
        return redirect(url_for("employee.applications"))
    
    if request.method == "POST":
        # Update application status to SELECTED
        db.execute(
            "UPDATE applications SET status = 'SELECTED' WHERE id = ?",
            (app_id,)
        )
        
        # Send notification email to employer
        from services import emailer
        employer_user = db.query_one(
            "SELECT users.email, users.name FROM users WHERE users.id = ?",
            (app_dict.get("employer_id"),)
        )
        if employer_user:
            employer_dict = dict(employer_user)
            email_body = f"""Dear {employer_dict.get('name', 'Employer')},

Great news! The candidate {app_dict.get('candidate_name')} has accepted the job offer for the position of {app_dict.get('title')}.

Candidate Details:
• Name: {app_dict.get('candidate_name')}
• Email: {app_dict.get('email')}
• Position: {app_dict.get('title')}
• Joining Date: {app_dict.get('offer_joining_date', 'N/A')}
• CTC: {app_dict.get('offer_ctc', 'N/A')}

The candidate has been moved to the SELECTED status. You can proceed with onboarding activities.

Best regards,
Technical Review System"""
            
            try:
                emailer.send_mail(
                    employer_dict.get('email'),
                    f"Offer Accepted - {app_dict.get('title')}",
                    email_body
                )
            except Exception as e:
                print(f"Failed to send email to employer: {e}")
        
        flash("Offer accepted successfully! The employer has been notified.")
        return redirect(url_for("employee.applications"))
    
    return render_template("employee/accept_offer.html", application=app_dict)


@bp.route("/offers/<int:app_id>/reject", methods=["GET", "POST"])
@bp.route("/applications/<int:app_id>/upload-documents", methods=["GET", "POST"])
def upload_documents(app_id):
    """Upload requested documents for an application"""
    guard = require_employee()
    if guard:
        return guard
    
    employee_id = session.get("user_id")
    
    # Check if application belongs to this employee
    app_row = db.query_one(
        "SELECT applications.*, users.name as candidate_name, jobs.title "
        "FROM applications JOIN users ON users.id = applications.employee_id "
        "JOIN jobs ON jobs.id = applications.job_id "
        "WHERE applications.id = ? AND applications.employee_id = ?",
        (app_id, employee_id),
    )
    if not app_row:
        flash("Application not found or access denied.")
        return redirect(url_for("employee.dashboard"))
    
    app_dict = dict(app_row)
    
    # Check if documents have been requested
    document_request = db.query_one(
        "SELECT * FROM document_requests WHERE application_id = ?",
        (app_id,)
    )
    
    if not document_request:
        flash("No document request found for this application.")
        return redirect(url_for("employee.dashboard"))
    
    request_dict = dict(document_request)
    requested_docs = [doc.strip() for doc in request_dict.get('requested_documents', '').split(',') if doc.strip()]
    
    # Get already uploaded documents
    uploaded_docs = db.query_all(
        "SELECT * FROM document_uploads WHERE application_id = ? ORDER BY uploaded_at DESC",
        (app_id,)
    )
    uploaded_dicts = [dict(doc) for doc in uploaded_docs] if uploaded_docs else []
    
    # Create a map of document name to uploaded file
    uploaded_map = {}
    for upload in uploaded_dicts:
        doc_name = upload.get('document_name', '')
        if doc_name not in uploaded_map:
            uploaded_map[doc_name] = upload
    
    if request.method == "POST":
        # Create document_uploads table if it doesn't exist
        try:
            db.execute("""
                CREATE TABLE IF NOT EXISTS document_uploads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    application_id INTEGER NOT NULL,
                    document_name TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    file_name TEXT NOT NULL,
                    file_size INTEGER,
                    uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (application_id) REFERENCES applications(id)
                )
            """)
            
            # Process each requested document
            uploaded_count = 0
            for doc_name in requested_docs:
                file_key = f"document_{doc_name.replace(' ', '_').lower()}"
                uploaded_file = request.files.get(file_key)
                
                if uploaded_file and uploaded_file.filename:
                    # Validate file type
                    allowed_extensions = {'.pdf', '.doc', '.docx'}
                    file_ext = os.path.splitext(uploaded_file.filename)[1].lower()
                    if file_ext not in allowed_extensions:
                        flash(f"Invalid file type for {doc_name}. Please upload a PDF, DOC, or DOCX file.")
                        continue
                    
                    # Validate file size (max 5MB)
                    uploaded_file.seek(0, os.SEEK_END)
                    file_size = uploaded_file.tell()
                    uploaded_file.seek(0)
                    if file_size > 5 * 1024 * 1024:  # 5MB
                        flash(f"File size exceeds 5MB limit for {doc_name}. Please upload a smaller file.")
                        continue
                    
                    # Create uploads directory if it doesn't exist
                    uploads_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "uploads", "documents")
                    os.makedirs(uploads_dir, exist_ok=True)
                    
                    # Generate unique filename
                    unique_filename = f"{employee_id}_{app_id}_{secrets.token_hex(8)}{file_ext}"
                    file_path = os.path.join(uploads_dir, unique_filename)
                    
                    # Save file
                    uploaded_file.save(file_path)
                    
                    # Check if document already uploaded (update) or insert new
                    existing = db.query_one(
                        "SELECT id FROM document_uploads WHERE application_id = ? AND document_name = ?",
                        (app_id, doc_name)
                    )
                    
                    if existing:
                        # Update existing upload
                        old_upload = dict(existing)
                        old_file_path = db.query_one(
                            "SELECT file_path FROM document_uploads WHERE id = ?",
                            (old_upload['id'],)
                        )
                        if old_file_path:
                            old_path = dict(old_file_path).get('file_path')
                            if old_path and os.path.exists(old_path):
                                try:
                                    os.remove(old_path)
                                except:
                                    pass
                        
                        db.execute(
                            "UPDATE document_uploads SET file_path = ?, file_name = ?, file_size = ?, uploaded_at = CURRENT_TIMESTAMP WHERE application_id = ? AND document_name = ?",
                            (file_path, uploaded_file.filename, file_size, app_id, doc_name)
                        )
                    else:
                        # Insert new upload
                        db.execute(
                            "INSERT INTO document_uploads (application_id, document_name, file_path, file_name, file_size) VALUES (?, ?, ?, ?, ?)",
                            (app_id, doc_name, file_path, uploaded_file.filename, file_size)
                        )
                    
                    uploaded_count += 1
            
            if uploaded_count > 0:
                # Update document request status
                db.execute(
                    "UPDATE document_requests SET status = 'UPLOADED' WHERE application_id = ?",
                    (app_id,)
                )
                
                # Send notification email to employer
                try:
                    from services import emailer
                    employer_email = db.query_one(
                        "SELECT users.email FROM jobs JOIN users ON users.id = jobs.employer_id WHERE jobs.id = ?",
                        (app_dict['job_id'],)
                    )
                    if employer_email:
                        emp_email = dict(employer_email).get('email')
                        email_body = f"""Dear Employer,

The candidate {app_dict['candidate_name']} has uploaded {uploaded_count} document(s) for the position of {app_dict['title']}.

You can review the uploaded documents in the application details page.

Application ID: {app_id}

Best regards,
Technical Review System"""
                        
                        emailer.send_mail(
                            emp_email,
                            f"Documents Uploaded - {app_dict['title']}",
                            email_body
                        )
                except Exception as e:
                    print(f"Error sending notification email to employer: {e}")
                
                flash(f"Successfully uploaded {uploaded_count} document(s)!")
            else:
                flash("No valid documents were uploaded. Please check file types and sizes.")
            
            return redirect(url_for("employee.upload_documents", app_id=app_id))
            
        except Exception as e:
            flash(f"Error uploading documents: {str(e)}")
            return render_template("employee/upload_documents.html", 
                                 application=app_dict, 
                                 requested_docs=requested_docs,
                                 uploaded_map=uploaded_map)
    
    # GET request - show upload form
    return render_template("employee/upload_documents.html", 
                         application=app_dict, 
                         requested_docs=requested_docs,
                         uploaded_map=uploaded_map)


def reject_offer(app_id):
    """Reject job offer with reason"""
    guard = require_employee()
    if guard:
        return guard
    user_id = session["user_id"]
    
    # Get application details
    app_row = db.query_one(
        """SELECT applications.*, jobs.title, employers.company_name, 
           users.name as candidate_name, users.email,
           employers.id as employer_id
           FROM applications 
           JOIN jobs ON jobs.id = applications.job_id
           JOIN employers ON employers.id = jobs.employer_id
           JOIN users ON users.id = applications.employee_id
           WHERE applications.id = ? AND applications.employee_id = ?""",
        (app_id, user_id)
    )
    
    if not app_row:
        flash("Offer not found.")
        return redirect(url_for("employee.applications"))
    
    app_dict = dict(app_row)
    
    # Check if offer is sent
    if app_dict.get("status") != "OFFER_SENT":
        flash("No offer available for this application.")
        return redirect(url_for("employee.applications"))
    
    if request.method == "POST":
        rejection_reason = request.form.get("rejection_reason", "")
        
        if not rejection_reason or not rejection_reason.strip():
            flash("Please provide a reason for rejecting the offer.")
            return render_template("employee/reject_offer.html", application=app_dict)
        
        # Store rejection reason and update status back to SHORTLISTED
        db.execute(
            """UPDATE applications SET status = 'SHORTLISTED', offer_rejection_reason = ? 
               WHERE id = ?""",
            (rejection_reason, app_id)
        )
        
        # Send notification email to employer with rejection reason
        from services import emailer
        employer_user = db.query_one(
            "SELECT users.email, users.name FROM users WHERE users.id = ?",
            (app_dict.get("employer_id"),)
        )
        if employer_user:
            employer_dict = dict(employer_user)
            email_body = f"""Dear {employer_dict.get('name', 'Employer')},

We regret to inform you that the candidate {app_dict.get('candidate_name')} has declined the job offer for the position of {app_dict.get('title')}.

Candidate Details:
• Name: {app_dict.get('candidate_name')}
• Email: {app_dict.get('email')}
• Position: {app_dict.get('title')}

Rejection Reason:
{rejection_reason}

The application status has been updated to SHORTLISTED. You may consider other candidates or reach out to this candidate if needed.

Best regards,
Technical Review System"""
            
            try:
                emailer.send_mail(
                    employer_dict.get('email'),
                    f"Offer Declined - {app_dict.get('title')}",
                    email_body
                )
            except Exception as e:
                print(f"Failed to send email to employer: {e}")
        
        flash("Offer rejection has been sent to the employer. Thank you for your response.")
        return redirect(url_for("employee.applications"))
    
    return render_template("employee/reject_offer.html", application=app_dict)

