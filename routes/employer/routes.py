import secrets
from datetime import datetime, timedelta
from flask import Blueprint, render_template, request, redirect, url_for, session, flash, send_file
from werkzeug.security import generate_password_hash
import db
import os
from services import emailer
from services import crypto
from services.ai_client import compute_fit_score, calculate_initial_risk_level
from flask import Response

bp = Blueprint("employer", __name__, url_prefix="/employer")


def require_employer():
    if session.get("role") != "EMPLOYER":
        return redirect(url_for("login"))
    return None


@bp.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username")
        name = request.form.get("name")
        email = request.form.get("email")
        password = request.form.get("password")
        company = request.form.get("company_name")
        
        # Check if user with same username or email is blocked
        blocked_user = db.query_one(
            "SELECT username, email, status FROM users WHERE (username = ? OR email = ?) AND status = 'BLOCKED'",
            (username, email)
        )
        
        if blocked_user:
            blocked_dict = dict(blocked_user)
            flash("Registration failed. This account has been blocked. Please contact the administrator.")
            return render_template("employer/employer_register.html")
        
        # Check if username or email already exists (for active users)
        existing_user = db.query_one(
            "SELECT username, email FROM users WHERE username = ? OR email = ?",
            (username, email)
        )
        
        if existing_user:
            flash("Registration failed. Username or email is already in use.")
            return render_template("employer/employer_register.html")
        
        hash_pw = generate_password_hash(password, method='pbkdf2:sha256')
        try:
            user_id = db.execute(
                "INSERT INTO users (role, username, email, password_hash, name, status) VALUES ('EMPLOYER', ?, ?, ?, ?, 'ACTIVE')",
                (username, email, hash_pw, name),
            )
            db.execute(
                "INSERT INTO employers (id, company_name, verification_status) VALUES (?, ?, 'PENDING')",
                (user_id, company),
            )
            flash("Registered. Await admin approval.")
            return redirect(url_for("login"))
        except Exception:
            flash("Registration failed (email may be used).")
    return render_template("employer/employer_register.html")


@bp.route("/dashboard")
def dashboard():
    """Redirect to overview"""
    return redirect(url_for("employer.overview"))


@bp.route("/overview")
def overview():
    guard = require_employer()
    if guard:
        return guard
    employer_id = session["user_id"]
    
    # Get all jobs
    jobs = db.query_all("SELECT * FROM jobs WHERE employer_id = ? ORDER BY created_at DESC", (employer_id,))
    
    # Comprehensive statistics
    total_jobs = db.query_one("SELECT COUNT(*) as c FROM jobs WHERE employer_id = ?", (employer_id,))
    total_apps = db.query_one(
        "SELECT COUNT(*) as c FROM applications JOIN jobs ON jobs.id = applications.job_id WHERE jobs.employer_id = ?",
        (employer_id,)
    )
    total_tests = db.query_one(
        "SELECT COUNT(*) as c FROM tests JOIN applications ON applications.id = tests.application_id "
        "JOIN jobs ON jobs.id = applications.job_id WHERE jobs.employer_id = ?",
        (employer_id,)
    )
    completed_tests = db.query_one(
        "SELECT COUNT(*) as c FROM tests JOIN applications ON applications.id = tests.application_id "
        "JOIN jobs ON jobs.id = applications.job_id WHERE jobs.employer_id = ? AND tests.status = 'COMPLETED'",
        (employer_id,)
    )
    avg_score = db.query_one(
        "SELECT AVG(tests.score) as a FROM tests JOIN applications ON applications.id = tests.application_id "
        "JOIN jobs ON jobs.id = applications.job_id WHERE jobs.employer_id = ? AND tests.status = 'COMPLETED'",
        (employer_id,)
    )
    shortlisted = db.query_one(
        "SELECT COUNT(*) as c FROM applications JOIN jobs ON jobs.id = applications.job_id "
        "WHERE jobs.employer_id = ? AND applications.status IN ('SHORTLISTED', 'SELECTED')",
        (employer_id,)
    )
    selected = db.query_one(
        "SELECT COUNT(*) as c FROM applications JOIN jobs ON jobs.id = applications.job_id "
        "WHERE jobs.employer_id = ? AND applications.status = 'SELECTED'",
        (employer_id,)
    )
    under_review = db.query_one(
        "SELECT COUNT(*) as c FROM applications JOIN jobs ON jobs.id = applications.job_id "
        "WHERE jobs.employer_id = ? AND applications.status = 'UNDER_REVIEW'",
        (employer_id,)
    )
    avg_fit_score = db.query_one(
        "SELECT AVG(applications.ai_fit_score) as a FROM applications JOIN jobs ON jobs.id = applications.job_id "
        "WHERE jobs.employer_id = ? AND applications.ai_fit_score IS NOT NULL",
        (employer_id,)
    )
    
    return render_template(
        "employer/overview.html",
        jobs=jobs,
        total_jobs=total_jobs["c"] if total_jobs else 0,
        total_apps=total_apps["c"] if total_apps else 0,
        total_tests=total_tests["c"] if total_tests else 0,
        completed_tests=completed_tests["c"] if completed_tests else 0,
        avg_score=round(avg_score["a"], 1) if avg_score and avg_score["a"] is not None else 0,
        shortlisted=shortlisted["c"] if shortlisted else 0,
        selected=selected["c"] if selected else 0,
        under_review=under_review["c"] if under_review else 0,
        avg_fit_score=round(avg_fit_score["a"], 1) if avg_fit_score and avg_fit_score["a"] is not None else 0,
    )


@bp.route("/jobs")
def jobs():
    guard = require_employer()
    if guard:
        return guard
    employer_id = session["user_id"]
    
    # Add status column if it doesn't exist
    try:
        db.execute("ALTER TABLE jobs ADD COLUMN status TEXT DEFAULT 'OPEN'")
    except:
        pass  # Column might already exist
    
    jobs_list = db.query_all(
        "SELECT jobs.*, "
        "(SELECT COUNT(*) FROM applications WHERE applications.job_id = jobs.id) as app_count, "
        "(SELECT COUNT(*) FROM applications JOIN tests ON tests.application_id = applications.id "
        "WHERE applications.job_id = jobs.id AND tests.status = 'COMPLETED') as completed_tests "
        "FROM jobs WHERE employer_id = ? ORDER BY created_at DESC",
        (employer_id,)
    )
    return render_template("employer/jobs.html", jobs=jobs_list)


@bp.route("/jobs/new", methods=["GET", "POST"])
def new_job():
    guard = require_employer()
    if guard:
        return guard
    if request.method == "POST":
        # Core Job Information
        title = request.form.get("title")
        seniority_level = request.form.get("seniority_level")
        department_team = request.form.get("department_team")
        reporting_manager = request.form.get("reporting_manager", "")
        
        # Location & Work Arrangement
        location = request.form.get("location")
        work_arrangement = request.form.get("work_arrangement")
        employment_type = request.form.get("employment_type")
        work_schedule = request.form.get("work_schedule", "")
        
        # Company & Role Overview
        company_overview = request.form.get("company_overview")
        role_summary = request.form.get("role_summary")
        key_responsibilities = request.form.get("key_responsibilities")
        description = request.form.get("description", "")
        
        # Qualifications & Requirements
        experience_level = request.form.get("experience_level")
        required_education = request.form.get("required_education", "")
        required_technical_skills = request.form.get("required_technical_skills")
        required_soft_skills = request.form.get("required_soft_skills", "")
        preferred_skills = request.form.get("preferred_skills", "")
        required_skills = request.form.get("required_skills", "")
        
        # Compensation & Benefits
        salary_range = request.form.get("salary_range")
        benefits = request.form.get("benefits")
        
        # Application Process
        application_materials = request.form.get("application_materials", "")
        hiring_process = request.form.get("hiring_process", "")
        application_deadline = request.form.get("application_deadline", "")
        contact_info = request.form.get("contact_info", "")
        
        # Assessment Configuration
        duration = int(request.form.get("duration_minutes", "30"))
        num_questions = int(request.form.get("num_questions", "5"))
        passing_score = int(request.form.get("passing_score", "50"))
        tab_limit = int(request.form.get("tab_switch_limit", "3"))
        
        # Create test config
        test_config_id = db.execute(
            "INSERT INTO test_configs (duration_minutes, num_questions, passing_score, tab_switch_limit) VALUES (?, ?, ?, ?)",
            (duration, num_questions, passing_score, tab_limit),
        )
        
        # Insert job with all fields
        db.execute(
            """INSERT INTO jobs (employer_id, title, description, required_skills, experience_level, location, test_config_id,
               seniority_level, department_team, reporting_manager, work_arrangement, employment_type, work_schedule,
               company_overview, role_summary, key_responsibilities, required_education, required_technical_skills,
               required_soft_skills, preferred_skills, salary_range, benefits, application_materials, hiring_process,
               application_deadline, contact_info)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (session["user_id"], title, description, required_skills, experience_level, location, test_config_id,
             seniority_level, department_team, reporting_manager, work_arrangement, employment_type, work_schedule,
             company_overview, role_summary, key_responsibilities, required_education, required_technical_skills,
             required_soft_skills, preferred_skills, salary_range, benefits, application_materials, hiring_process,
             application_deadline, contact_info),
        )
        flash("Job created successfully!")
        return redirect(url_for("employer.jobs"))
    return render_template("employer/job_new.html")


@bp.route("/applications")
def all_applications():
    guard = require_employer()
    if guard:
        return guard
    employer_id = session["user_id"]
    apps = db.query_all(
        "SELECT applications.*, users.name as candidate_name, jobs.title as job_title, jobs.description, "
        "jobs.required_skills, jobs.experience_level, tests.score, tests.proctoring_risk, tests.id as test_id, "
        "applications.ai_fit_score, applications.ai_summary "
        "FROM applications JOIN users ON users.id = applications.employee_id "
        "JOIN jobs ON jobs.id = applications.job_id "
        "LEFT JOIN tests ON tests.application_id = applications.id "
        "WHERE jobs.employer_id = ? ORDER BY applications.applied_at DESC",
        (employer_id,),
    )
    # Convert Row objects to dictionaries and calculate missing scores
    processed_apps = []
    for app in apps:
        app_dict = dict(app)
        
        # If AI fit score is missing, calculate it
        if app_dict.get("ai_fit_score") is None or app_dict.get("ai_fit_score") == '':
            employee_profile = db.query_one(
                "SELECT skills_text, experience FROM employees WHERE id = ?",
                (app_dict.get("employee_id"),)
            )
            if employee_profile:
                emp_dict = dict(employee_profile)
                skills_text = emp_dict.get("skills_text") or ""
                job_description = (app_dict.get("description") or "") + " " + (app_dict.get("required_skills") or "")
                fit_score, fit_summary = compute_fit_score(skills_text, job_description, test_score=None)
                # Update in database
                db.execute(
                    "UPDATE applications SET ai_fit_score = ?, ai_summary = ? WHERE id = ?",
                    (fit_score, fit_summary, app_dict.get("id"))
                )
                app_dict["ai_fit_score"] = fit_score
                app_dict["ai_summary"] = fit_summary
        
        # If risk level is missing and test exists, calculate it
        if (app_dict.get("proctoring_risk") is None or app_dict.get("proctoring_risk") == '') and app_dict.get("test_id"):
            employee_profile = db.query_one(
                "SELECT skills_text, experience FROM employees WHERE id = ?",
                (app_dict.get("employee_id"),)
            )
            if employee_profile:
                emp_dict = dict(employee_profile)
                skills_text = emp_dict.get("skills_text") or ""
                experience = emp_dict.get("experience") or ""
                job_requirements = app_dict.get("required_skills") or ""
                job_experience_level = app_dict.get("experience_level") or ""
                initial_risk = calculate_initial_risk_level(skills_text, job_requirements, experience, job_experience_level)
                # Update in database
                db.execute(
                    "UPDATE tests SET proctoring_risk = ? WHERE id = ?",
                    (initial_risk, app_dict.get("test_id"))
                )
                app_dict["proctoring_risk"] = initial_risk
        
        processed_apps.append(app_dict)
    return render_template("employer/applications.html", applications=processed_apps)


@bp.route("/analytics")
def analytics():
    guard = require_employer()
    if guard:
        return guard
    employer_id = session["user_id"]
    
    # Status breakdown
    status_breakdown = db.query_all(
        "SELECT applications.status, COUNT(*) as count FROM applications "
        "JOIN jobs ON jobs.id = applications.job_id "
        "WHERE jobs.employer_id = ? GROUP BY applications.status",
        (employer_id,)
    )
    
    # Job performance
    job_performance = db.query_all(
        "SELECT jobs.title, COUNT(applications.id) as app_count, "
        "AVG(tests.score) as avg_score, COUNT(CASE WHEN applications.status IN ('SHORTLISTED', 'SELECTED') THEN 1 END) as shortlisted "
        "FROM jobs LEFT JOIN applications ON applications.job_id = jobs.id "
        "LEFT JOIN tests ON tests.application_id = applications.id "
        "WHERE jobs.employer_id = ? GROUP BY jobs.id ORDER BY app_count DESC",
        (employer_id,)
    )
    
    # Recent applications
    recent_apps = db.query_all(
        "SELECT applications.applied_at, jobs.title, users.name as candidate_name, applications.status "
        "FROM applications JOIN jobs ON jobs.id = applications.job_id "
        "JOIN users ON users.id = applications.employee_id "
        "WHERE jobs.employer_id = ? ORDER BY applications.applied_at DESC LIMIT 10",
        (employer_id,)
    )
    
    return render_template(
        "employer/analytics.html",
        status_breakdown=status_breakdown,
        job_performance=job_performance,
        recent_apps=recent_apps,
    )


@bp.route("/jobs/<int:job_id>/close", methods=["POST"])
def close_job(job_id):
    """Close a job posting"""
    guard = require_employer()
    if guard:
        return guard
    
    employer_id = session["user_id"]
    
    # Verify the job belongs to this employer
    job_row = db.query_one(
        "SELECT * FROM jobs WHERE id = ? AND employer_id = ?",
        (job_id, employer_id)
    )
    if not job_row:
        flash("Job not found or you don't have permission to close it.")
        return redirect(url_for("employer.jobs"))
    
    # Add status column if it doesn't exist
    try:
        db.execute("ALTER TABLE jobs ADD COLUMN status TEXT DEFAULT 'OPEN'")
    except:
        pass  # Column might already exist
    
    # Update job status to CLOSED
    db.execute(
        "UPDATE jobs SET status = 'CLOSED' WHERE id = ?",
        (job_id,)
    )
    
    flash(f"Job '{dict(job_row).get('title')}' has been closed. New applications will not be accepted.", "success")
    return redirect(url_for("employer.jobs"))


@bp.route("/jobs/<int:job_id>/applications")
def applications(job_id):
    guard = require_employer()
    if guard:
        return guard
    apps = db.query_all(
        "SELECT applications.*, users.name as candidate_name, tests.score, tests.proctoring_risk, tests.id as test_id, "
        "applications.ai_fit_score, applications.ai_summary, jobs.description, jobs.required_skills, jobs.experience_level "
        "FROM applications JOIN users ON users.id = applications.employee_id "
        "JOIN jobs ON jobs.id = applications.job_id "
        "LEFT JOIN tests ON tests.application_id = applications.id "
        "WHERE job_id = ? ORDER BY applications.applied_at DESC",
        (job_id,),
    )
    # Convert Row objects to dictionaries and calculate missing scores
    processed_apps = []
    for app in apps:
        app_dict = dict(app)
        
        # If AI fit score is missing, calculate it
        if app_dict.get("ai_fit_score") is None or app_dict.get("ai_fit_score") == '':
            employee_profile = db.query_one(
                "SELECT skills_text, experience FROM employees WHERE id = ?",
                (app_dict.get("employee_id"),)
            )
            if employee_profile:
                emp_dict = dict(employee_profile)
                skills_text = emp_dict.get("skills_text") or ""
                job_description = (app_dict.get("description") or "") + " " + (app_dict.get("required_skills") or "")
                fit_score, fit_summary = compute_fit_score(skills_text, job_description, test_score=None)
                # Update in database
                db.execute(
                    "UPDATE applications SET ai_fit_score = ?, ai_summary = ? WHERE id = ?",
                    (fit_score, fit_summary, app_dict.get("id"))
                )
                app_dict["ai_fit_score"] = fit_score
                app_dict["ai_summary"] = fit_summary
        
        # If risk level is missing and test exists, calculate it
        if (app_dict.get("proctoring_risk") is None or app_dict.get("proctoring_risk") == '') and app_dict.get("test_id"):
            employee_profile = db.query_one(
                "SELECT skills_text, experience FROM employees WHERE id = ?",
                (app_dict.get("employee_id"),)
            )
            if employee_profile:
                emp_dict = dict(employee_profile)
                skills_text = emp_dict.get("skills_text") or ""
                experience = emp_dict.get("experience") or ""
                job_requirements = app_dict.get("required_skills") or ""
                job_experience_level = app_dict.get("experience_level") or ""
                initial_risk = calculate_initial_risk_level(skills_text, job_requirements, experience, job_experience_level)
                # Update in database
                db.execute(
                    "UPDATE tests SET proctoring_risk = ? WHERE id = ?",
                    (initial_risk, app_dict.get("test_id"))
                )
                app_dict["proctoring_risk"] = initial_risk
        
        processed_apps.append(app_dict)
    return render_template("employer/employer_applications.html", applications=processed_apps, job_id=job_id)


@bp.route("/applications/<int:app_id>")
def application_detail(app_id):
    guard = require_employer()
    if guard:
        return guard
    app_row = db.query_one(
        """SELECT applications.*, users.name as candidate_name, users.email, users.phone, jobs.title, jobs.id as job_id, 
           tests.id as test_id, tests.score, tests.proctoring_risk, applications.ai_fit_score, applications.ai_summary,
           applications.offer_joining_date, applications.offer_ctc, applications.offer_details, 
           applications.offer_additional_info, applications.offer_rejection_reason,
           applications.application_experience, applications.application_skills, applications.application_location,
           applications.application_education, applications.application_cover_letter, applications.application_resume_path
           FROM applications JOIN users ON users.id = applications.employee_id 
           JOIN jobs ON jobs.id = applications.job_id 
           LEFT JOIN tests ON tests.application_id = applications.id 
           WHERE applications.id = ?""",
        (app_id,),
    )
    if not app_row:
        return redirect(url_for("employer.dashboard"))
    
    # Convert to dict
    app_dict = dict(app_row)
    
    # Check if assessment test already scheduled (get the latest pending one)
    # Exclude COMPLETED and NOT_ATTENDED interviews to show only pending ones
    interview = db.query_one(
        "SELECT * FROM interviews WHERE application_id = ? AND status NOT IN ('COMPLETED', 'NOT_ATTENDED') ORDER BY created_at DESC LIMIT 1",
        (app_id,)
    )
    interview_dict = dict(interview) if interview else None
    
    # Calculate round number for the current interview
    interview_round = None
    if interview_dict:
        # Get all interviews for this application ordered by creation time
        all_interviews_for_round = db.query_all(
            "SELECT id, created_at FROM interviews WHERE application_id = ? ORDER BY created_at ASC",
            (app_id,)
        )
        # Find the position of this interview in the list
        current_interview_id = interview_dict.get("id")
        for idx, inv in enumerate(all_interviews_for_round):
            if dict(inv).get("id") == current_interview_id:
                interview_round = idx + 1  # 1-based round number
                break
    
    # Check if interview is expired
    is_interview_expired = False
    if interview_dict:
        expiry_at = interview_dict.get("expiry_at")
        if expiry_at:
            try:
                expiry_dt = datetime.strptime(expiry_at, "%Y-%m-%d %H:%M:%S")
                if datetime.now() > expiry_dt:
                    is_interview_expired = True
            except:
                pass
    
    # Determine interview type: online if interview_link exists, offline if not
    interview_type = None
    if interview_dict:
        if interview_dict.get("interview_link"):
            interview_type = "online"
        else:
            interview_type = "offline"
    
    # Get the latest completed interview/test
    latest_completed_interview = None
    completed_interviews = db.query_all(
        "SELECT * FROM interviews WHERE application_id = ? AND status = 'COMPLETED' ORDER BY interview_date DESC LIMIT 1",
        (app_id,)
    )
    if completed_interviews:
        latest_completed_interview = dict(completed_interviews[0])
    
    # Minimum AI fit score threshold for assessment test (60%)
    min_fit_score = 60
    score_below_minimum = (
        app_dict.get("ai_fit_score") is not None and 
        app_dict.get("ai_fit_score") < min_fit_score
    )
    # Determine what actions are available based on status
    current_status = app_dict.get("status")
    
    can_schedule_interview = (
        interview_dict is None and
        current_status not in ["REJECTED", "OFFER_SENT", "SELECTED"]
    )
    can_reject = (
        current_status not in ["REJECTED", "OFFER_SENT", "SELECTED"]
    )
    # Disable selection and further rounds if there's a pending interview (not expired)
    has_pending_interview = interview_dict is not None and not is_interview_expired
    
    can_send_selection = (
        current_status not in ["REJECTED", "OFFER_SENT", "SELECTED"] and
        latest_completed_interview is not None and
        not has_pending_interview
    )
    can_send_further_rounds = (
        current_status not in ["REJECTED", "OFFER_SENT", "SELECTED"] and
        latest_completed_interview is not None and
        not has_pending_interview
    )
    
    # Check if documents have been requested
    document_request = db.query_one(
        "SELECT * FROM document_requests WHERE application_id = ?",
        (app_id,)
    )
    has_document_request = document_request is not None
    document_request_dict = dict(document_request) if document_request else None
    
    # Check if documents have been uploaded and get the list
    documents_uploaded = False
    uploaded_docs_count = 0
    uploaded_documents = []
    if has_document_request:
        uploads = db.query_all(
            "SELECT * FROM document_uploads WHERE application_id = ? ORDER BY uploaded_at DESC",
            (app_id,)
        )
        if uploads:
            uploaded_documents = [dict(upload) for upload in uploads]
            documents_uploaded = True
            uploaded_docs_count = len(uploaded_documents)
    
    ai_report = db.query_one("SELECT * FROM ai_reports WHERE application_id = ?", (app_id,))
    
    # Get all assessments for this application (for multiple rounds)
    # Get all interviews first, then match with their tests
    # Use DISTINCT and GROUP BY to ensure no duplicates from database
    all_interviews = db.query_all(
        """SELECT id, application_id, interview_date, interview_link, token, status, 
           expiry_at, expiry_hours, num_questions, notes, created_at
           FROM interviews 
           WHERE application_id = ? 
           GROUP BY id
           ORDER BY created_at ASC""",
        (app_id,)
    )
    
    # Get all tests for this application
    all_tests = db.query_all(
        """SELECT id, application_id, test_config_id, token, expiry_at, created_at, 
           status, score, proctoring_risk
           FROM tests 
           WHERE application_id = ? 
           GROUP BY id
           ORDER BY created_at ASC""",
        (app_id,)
    )
    
    # Convert to list of dicts for easier manipulation
    interviews_list = [dict(i) for i in all_interviews]
    tests_list = [dict(t) for t in all_tests]
    
    # Track which tests have been assigned to interviews
    used_test_ids = set()
    # Track which interviews have been added to prevent duplicates
    used_interview_ids = set()
    assessments_list = []
    
    # First, deduplicate interviews list (in case of database duplicates)
    # Use a dictionary keyed by interview_id to ensure uniqueness
    unique_interviews_dict = {}
    for interview_dict in interviews_list:
        interview_id = interview_dict.get("id")
        if interview_id:
            # If we haven't seen this interview_id, or if this one has a more recent created_at, use it
            if interview_id not in unique_interviews_dict:
                unique_interviews_dict[interview_id] = interview_dict
            else:
                # Compare created_at to keep the most recent one
                existing_created = unique_interviews_dict[interview_id].get("created_at")
                current_created = interview_dict.get("created_at")
                if current_created and (not existing_created or current_created > existing_created):
                    unique_interviews_dict[interview_id] = interview_dict
    
    interviews_list = list(unique_interviews_dict.values())
    # Re-sort by created_at after deduplication
    interviews_list.sort(key=lambda x: x.get("created_at") or "")
    
    # Process each interview in order and match with tests
    # Strategy: Match by creation time - test created after interview but before next interview
    # Use strict > comparison to avoid matching tests created at the same time
    for idx, interview_dict in enumerate(interviews_list):
        interview_id = interview_dict.get("id")
        
        # Skip if this interview was already processed (prevent duplicates)
        if interview_id in used_interview_ids:
            continue
        
        # Mark this interview as used immediately
        used_interview_ids.add(interview_id)
        
        interview_created = interview_dict.get("created_at")
        interview_date = interview_dict.get("interview_date")
        interview_status = interview_dict.get("status")
        
        # Find the test associated with this interview
        # Get the next interview's creation time to limit the search window
        next_interview_created = None
        if idx + 1 < len(interviews_list):
            next_interview_created = interviews_list[idx + 1].get("created_at")
        
        # Find test created after this interview, but before next interview
        test_row = None
        test_id = None
        
        # Track the best matching test (closest to interview creation time)
        best_match = None
        best_match_id = None
        best_match_time = None
        
        for test_dict in tests_list:
            candidate_test_id = test_dict.get("id")
            if candidate_test_id in used_test_ids:
                continue
            
            test_created = test_dict.get("created_at")
            if not test_created:
                continue
            
            # Test must be created AFTER this interview (strictly greater)
            if interview_created and test_created > interview_created:
                # If there's a next interview, test must be before it
                if next_interview_created:
                    if test_created < next_interview_created:
                        # Track the closest match (earliest test after interview)
                        if best_match_time is None or test_created < best_match_time:
                            best_match = test_dict
                            best_match_id = candidate_test_id
                            best_match_time = test_created
                else:
                    # This is the last interview, use the earliest matching test
                    if best_match_time is None or test_created < best_match_time:
                        best_match = test_dict
                        best_match_id = candidate_test_id
                        best_match_time = test_created
        
        # Use the best match found
        if best_match and best_match_id:
            test_row = best_match
            test_id = best_match_id
        
        # Build assessment dict - always show interview data first
        # Determine the correct status based on test and interview
        final_status = interview_status  # Default to interview status
        
        # If test exists for this interview, use test status
        if test_row and test_id:
            test_status = test_row.get("status")
            test_score = test_row.get("score")
            
            # Only show COMPLETED if test is actually completed AND has a score
            if test_status == "COMPLETED" and test_score is not None:
                final_status = "COMPLETED"
            elif test_status == "IN_PROGRESS":
                final_status = "IN_PROGRESS"
            elif test_status == "NOT_STARTED":
                final_status = "NOT_STARTED"
            elif test_status == "TERMINATED":
                final_status = "TERMINATED"
            # If test exists but status is unclear, keep interview status
        else:
            # No test exists yet - check interview status
            if interview_status == "COMPLETED":
                # Interview marked as completed (offline interview marked as attended)
                # Even without a test record, show as COMPLETED
                final_status = "COMPLETED"
            else:
                final_status = interview_status or "SCHEDULED"
        
        assessment_dict = {
            "interview_id": interview_id,
            "interview_status": interview_status,
            "interview_date": interview_date,
            "interview_created_at": interview_created,
            "test_id": None,
            "score": None,
            "status": final_status,  # Use calculated final status
            "created_at": interview_created or interview_date
        }
        
        # If test exists for this interview, add test data
        if test_row and test_id:
            assessment_dict["test_id"] = test_id
            assessment_dict["score"] = test_row.get("score")
            assessment_dict["created_at"] = test_row.get("created_at") or interview_created or interview_date
            used_test_ids.add(test_id)
            
            # Get feedback for this test
            feedback_row = db.query_one(
                "SELECT * FROM test_feedback WHERE test_id = ?",
                (test_id,)
            )
            assessment_dict["feedback"] = dict(feedback_row) if feedback_row else None
        
        assessments_list.append(assessment_dict)
    
    # Skip tests without associated interviews - only show scheduled interviews
    # This prevents showing dummy/orphaned test records
    # Only assessments with interview_id should be shown
    
    # Final deduplication pass - use dictionary keyed by interview_id to ensure uniqueness
    # This is the most important step to prevent duplicates
    # Create a unique key for each assessment: (interview_id, test_id)
    deduplicated_assessments_dict = {}
    seen_test_ids = set()
    
    for assessment in assessments_list:
        interview_id = assessment.get("interview_id")
        test_id = assessment.get("test_id")
        
        # Create a unique key for this assessment
        if interview_id:
            # Use interview_id as the primary key (one assessment per interview)
            key = interview_id
        elif test_id:
            # Skip tests without interviews - only show scheduled interviews
            # For tests without interviews, use test_id (but we'll filter these out)
            # Only include if it's a valid test that should be shown
            continue
        else:
            # Skip assessments without both interview_id and test_id
            continue
        
        # Skip if this test_id was already used in another assessment (unless it's the same interview)
        if test_id and test_id in seen_test_ids:
            # Check if this test_id belongs to a different interview
            existing_assessment = next(
                (a for a in deduplicated_assessments_dict.values() if a.get("test_id") == test_id),
                None
            )
            if existing_assessment and existing_assessment.get("interview_id") != interview_id:
                # This test_id is already used by a different interview - skip
                continue
        
        # If we haven't seen this key, add it
        if key not in deduplicated_assessments_dict:
            deduplicated_assessments_dict[key] = assessment
            if test_id:
                seen_test_ids.add(test_id)
        else:
            # If we've seen this key, prefer the one with a test_id or higher score
            existing = deduplicated_assessments_dict[key]
            if test_id and not existing.get("test_id"):
                # New one has test_id, existing doesn't - replace
                deduplicated_assessments_dict[key] = assessment
                seen_test_ids.add(test_id)
            elif test_id and existing.get("test_id") == test_id:
                # Same test_id - skip duplicate
                continue
            elif test_id and existing.get("test_id") and existing.get("test_id") != test_id:
                # Different test_ids for same interview - prefer the one with higher score
                existing_score = existing.get("score")
                current_score = assessment.get("score")
                if current_score is not None and (existing_score is None or current_score > existing_score):
                    # Remove old test_id from seen set
                    old_test_id = existing.get("test_id")
                    if old_test_id:
                        seen_test_ids.discard(old_test_id)
                    deduplicated_assessments_dict[key] = assessment
                    seen_test_ids.add(test_id)
    
    assessments_list = list(deduplicated_assessments_dict.values())
    
    # Sort by created_at DESCENDING (newest first for round numbering)
    assessments_list.sort(
        key=lambda x: (x.get("created_at") or x.get("interview_created_at") or ""), 
        reverse=True
    )
    
    # Get test results and feedback if test is completed
    test_results = None
    test_feedback = None
    questions_with_answers = []
    
    if latest_completed_interview or (app_dict.get("test_id") and interview_dict and interview_dict.get("status") == "COMPLETED"):
        # Get test feedback
        feedback_row = db.query_one(
            "SELECT * FROM test_feedback WHERE test_id = ?",
            (app_dict.get("test_id"),)
        )
        test_feedback = dict(feedback_row) if feedback_row else None
        
        # Get questions with answers and feedback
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
            (app_dict.get("test_id"),)
        )
        questions_with_answers = [dict(q) for q in questions]
        
        test_results = {
            "score": app_dict.get("score"),
            "total_questions": len(questions_with_answers),
            "correct_answers": sum(1 for q in questions_with_answers if q.get("is_correct") == 1),
            "questions": questions_with_answers
        }
    
    return render_template(
        "employer/employer_application_detail.html", 
        application=app_dict, 
        ai_report=ai_report,
        interview=interview_dict,
        interview_type=interview_type,
        interview_round=interview_round,
        is_interview_expired=is_interview_expired,
        can_schedule_interview=can_schedule_interview,
        can_reject=can_reject,
        can_send_selection=can_send_selection,
        can_send_further_rounds=can_send_further_rounds,
        has_document_request=has_document_request,
        document_request=document_request_dict,
        documents_uploaded=documents_uploaded,
        uploaded_docs_count=uploaded_docs_count,
        uploaded_documents=uploaded_documents,
        score_below_minimum=score_below_minimum,
        min_fit_score=min_fit_score,
        test_results=test_results,
        test_feedback=test_feedback,
        all_assessments=assessments_list
    )


@bp.route("/applications/<int:app_id>/schedule-interview", methods=["GET", "POST"])
def schedule_interview(app_id):
    guard = require_employer()
    if guard:
        return guard
    
    app_row = db.query_one(
        "SELECT applications.*, users.email, users.name as candidate_name, jobs.title "
        "FROM applications JOIN users ON users.id = applications.employee_id "
        "JOIN jobs ON jobs.id = applications.job_id "
        "WHERE applications.id = ?",
        (app_id,),
    )
    if not app_row:
        flash("Application not found.")
        return redirect(url_for("employer.dashboard"))
    
    app_dict = dict(app_row)
    
    # Check if already scheduled
    existing = db.query_one("SELECT id FROM interviews WHERE application_id = ?", (app_id,))
    if existing:
        flash("Assessment test already scheduled for this application.")
        return redirect(url_for("employer.application_detail", app_id=app_id))
    
    if request.method == "POST":
        interview_date = request.form.get("interview_date")
        interview_time = request.form.get("interview_time")
        expiry_hours = int(request.form.get("expiry_hours", 24))
        num_questions = int(request.form.get("num_questions", 10))
        notes = request.form.get("notes", "")
        
        if not interview_date or not interview_time:
            flash("Please provide both date and time.")
            return render_template("employer/schedule_interview.html", application=app_dict, app_id=app_id)
        
        # Combine date and time
        interview_datetime_str = f"{interview_date} {interview_time}"
        interview_datetime = datetime.strptime(interview_datetime_str, "%Y-%m-%d %H:%M")
        
        # Calculate expiry datetime based on scheduled date + expiry hours
        expiry_at = interview_datetime + timedelta(hours=expiry_hours)
        expiry_at_str = expiry_at.strftime("%Y-%m-%d %H:%M:%S")
        
        # Generate unique token for assessment test link
        token = secrets.token_urlsafe(16)
        interview_link = f"http://localhost:5000/interviews/{token}"
        
        # Create interview record (store num_questions for later use)
        # First check if num_questions column exists, if not add it
        try:
            db.execute(
                "INSERT INTO interviews (application_id, interview_date, interview_link, token, notes, status, expiry_hours, expiry_at, num_questions) "
                "VALUES (?, ?, ?, ?, ?, 'SCHEDULED', ?, ?, ?)",
                (app_id, interview_datetime_str, interview_link, token, notes, expiry_hours, expiry_at_str, num_questions)
            )
        except Exception:
            # Column doesn't exist yet, add it and retry
            try:
                db.execute("ALTER TABLE interviews ADD COLUMN num_questions INTEGER DEFAULT 10")
            except:
                pass  # Column might already exist
            db.execute(
                "INSERT INTO interviews (application_id, interview_date, interview_link, token, notes, status, expiry_hours, expiry_at, num_questions) "
                "VALUES (?, ?, ?, ?, ?, 'SCHEDULED', ?, ?, ?)",
                (app_id, interview_datetime_str, interview_link, token, notes, expiry_hours, expiry_at_str, num_questions)
            )
        
        # Generate AI questions for this assessment test NOW (when scheduling)
        from services import ai_client
        
        # Get the interview ID we just created
        interview_record = db.query_one(
            "SELECT id FROM interviews WHERE application_id = ? AND token = ? ORDER BY created_at DESC LIMIT 1",
            (app_id, token)
        )
        interview_id_for_questions = dict(interview_record).get("id") if interview_record else None
        
        # Get job details for question generation
        job_row = db.query_one(
            "SELECT description, required_skills FROM jobs WHERE id = ?",
            (app_dict.get("job_id"),)
        )
        job_dict = dict(job_row) if job_row else {}
        job_description = job_dict.get("description", "")
        required_skills = job_dict.get("required_skills", "")
        
        # Generate questions using AI (or templates as fallback)
        question_ids = []
        try:
            generated_questions = ai_client.generate_mcq_questions(
                job_description=job_description,
                required_skills=required_skills,
                num_questions=num_questions
            )
            
            # Store generated questions in database and link them to this interview
            for q in generated_questions:
                # Check if this question already exists (to avoid duplicates)
                existing = db.query_one(
                    "SELECT id FROM questions WHERE question_text = ? LIMIT 1",
                    (q.get("question_text", ""),)
                )
                
                if existing:
                    question_id = dict(existing).get("id")
                else:
                    # Insert new question
                    question_id = db.execute(
                        """INSERT INTO questions (domain, question_text, option_a, option_b, option_c, option_d, correct_option, difficulty)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                        (q.get("domain", "General"), q.get("question_text", ""), 
                         q.get("option_a", ""), q.get("option_b", ""), 
                         q.get("option_c", ""), q.get("option_d", ""), 
                         q.get("correct_option", "A"), q.get("difficulty", "Medium"))
                    )
                
                question_ids.append(question_id)
                
                # Link question to interview (create interview_questions table if needed)
                try:
                    db.execute(
                        "INSERT INTO interview_questions (interview_id, question_id) VALUES (?, ?)",
                        (interview_id_for_questions, question_id)
                    )
                except Exception:
                    # Table doesn't exist, create it
                    try:
                        db.execute(
                            "CREATE TABLE IF NOT EXISTS interview_questions (interview_id INTEGER, question_id INTEGER, PRIMARY KEY (interview_id, question_id))"
                        )
                        db.execute(
                            "INSERT INTO interview_questions (interview_id, question_id) VALUES (?, ?)",
                            (interview_id_for_questions, question_id)
                        )
                    except Exception as e:
                        print(f"Error creating/linking interview questions: {e}")
            
            flash(f"Assessment test scheduled with {len(question_ids)} questions generated. Email sent to candidate.", "success")
        except Exception as e:
            print(f"Error generating questions: {e}")
            flash(f"Assessment test scheduled, but question generation failed: {str(e)}. Questions will be generated when candidate starts the test.", "warning")
        
        # Update application status
        db.execute(
            "UPDATE applications SET status = 'SHORTLISTED' WHERE id = ?",
            (app_id,)
        )
        
        # Send email to candidate
        expiry_date_str = expiry_at.strftime("%Y-%m-%d")
        expiry_time_str = expiry_at.strftime("%H:%M")
        email_body = f"""Dear {app_dict['candidate_name']},

Congratulations! You have been shortlisted for the position of {app_dict['title']}.

Your assessment test has been scheduled:
Date: {interview_date}
Time: {interview_time}

Assessment Test Link: {interview_link}
Link Expires: {expiry_date_str} at {expiry_time_str} ({expiry_hours} hours after scheduled time)

Please join the assessment test using the link above at the scheduled time. The link will expire {expiry_hours} hours after the scheduled time.
"""
        if notes:
            email_body += f"\nAdditional Notes:\n{notes}\n"
        email_body += "\nBest regards,\nRecruitment Team"
        try:
            emailer.send_mail(
                app_dict['email'],
                f"Assessment Test Scheduled - {app_dict['title']}",
                email_body
            )
            flash("Assessment test scheduled and email sent to candidate.")
        except Exception as e:
            flash(f"Assessment test scheduled but email failed: {str(e)}")
        
        return redirect(url_for("employer.application_detail", app_id=app_id))
    
    return render_template("employer/schedule_interview.html", application=app_dict, app_id=app_id)


@bp.route("/applications/<int:app_id>/request-documents", methods=["GET", "POST"])
def request_documents(app_id):
    """Request documents from candidate before sending selection mail"""
    guard = require_employer()
    if guard:
        return guard
    
    app_row = db.query_one(
        "SELECT applications.*, users.name as candidate_name, users.email, jobs.title "
        "FROM applications JOIN users ON users.id = applications.employee_id "
        "JOIN jobs ON jobs.id = applications.job_id "
        "WHERE applications.id = ?",
        (app_id,),
    )
    if not app_row:
        flash("Application not found.")
        return redirect(url_for("employer.dashboard"))
    
    app_dict = dict(app_row)
    
    # Check if documents already requested
    existing_request = db.query_one(
        "SELECT * FROM document_requests WHERE application_id = ?",
        (app_id,)
    )
    
    if request.method == "POST":
        # Get document names from form (comma-separated or newline-separated)
        documents_text = request.form.get("documents", "").strip()
        if not documents_text:
            flash("Please specify at least one required document.")
            return render_template("employer/request_documents.html", application=app_dict, existing_request=existing_request)
        
        # Parse document names (split by comma or newline)
        document_names = [doc.strip() for doc in documents_text.replace('\n', ',').split(',') if doc.strip()]
        
        if not document_names:
            flash("Please specify at least one required document.")
            return render_template("employer/request_documents.html", application=app_dict, existing_request=existing_request)
        
        # Create or update document request
        try:
            # Create document_requests table if it doesn't exist
            db.execute("""
                CREATE TABLE IF NOT EXISTS document_requests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    application_id INTEGER NOT NULL,
                    requested_documents TEXT NOT NULL,
                    requested_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    status TEXT DEFAULT 'PENDING',
                    FOREIGN KEY (application_id) REFERENCES applications(id)
                )
            """)
            
            if existing_request:
                # Update existing request
                db.execute(
                    "UPDATE document_requests SET requested_documents = ?, requested_at = CURRENT_TIMESTAMP, status = 'PENDING' WHERE application_id = ?",
                    (','.join(document_names), app_id)
                )
                flash("Document request updated successfully!")
            else:
                # Create new request
                db.execute(
                    "INSERT INTO document_requests (application_id, requested_documents, status) VALUES (?, ?, 'PENDING')",
                    (app_id, ','.join(document_names))
                )
                flash("Document request sent successfully!")
            
            # Send email to candidate
            try:
                documents_list = '\n'.join([f"• {doc}" for doc in document_names])
                email_body = f"""Dear {app_dict['candidate_name']},

We are pleased to inform you that you have successfully qualified for the next stage of the recruitment process for the position of {app_dict['title']}.

Before we proceed with the final selection, we require the following documents from you:

{documents_list}

Please upload these documents through your candidate dashboard. You will receive a link to upload the documents shortly.

Upload Link: http://localhost:5000/employee/applications/{app_id}/upload-documents

Please ensure all documents are clear, legible, and in PDF, DOC, or DOCX format. Each file should not exceed 5MB.

If you have any questions or need assistance, please don't hesitate to contact us.

Best regards,
Recruitment Team"""
                
                html_body = f"""
<!DOCTYPE html>
<html>
<head>
    <style>
        body {{ font-family: Arial, sans-serif; line-height: 1.6; color: #333; }}
        .container {{ max-width: 600px; margin: 0 auto; padding: 20px; }}
        .header {{ background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); color: white; padding: 20px; border-radius: 8px 8px 0 0; }}
        .content {{ background: #f9f9f9; padding: 20px; border-radius: 0 0 8px 8px; }}
        .doc-box {{ background: white; padding: 15px; border-radius: 8px; margin: 15px 0; border-left: 4px solid #667eea; }}
        .btn {{ display: inline-block; padding: 12px 24px; background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); color: white; text-decoration: none; border-radius: 6px; margin-top: 15px; }}
        .footer {{ margin-top: 20px; padding-top: 20px; border-top: 1px solid #ddd; color: #666; font-size: 12px; }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h2 style="margin: 0;">Document Request</h2>
        </div>
        <div class="content">
            <p>Dear <strong>{app_dict['candidate_name']}</strong>,</p>
            <p>We are pleased to inform you that you have successfully qualified for the next stage of the recruitment process for the position of <strong>{app_dict['title']}</strong>.</p>
            <p>Before we proceed with the final selection, we require the following documents from you:</p>
            
            <div class="doc-box">
                <h3 style="margin-top: 0; color: #667eea;">📄 Required Documents</h3>
                <ul>
                    {''.join([f'<li>{doc}</li>' for doc in document_names])}
                </ul>
            </div>
            
            <p>Please upload these documents through your candidate dashboard using the link below:</p>
            <div style="text-align: center;">
                <a href="http://localhost:5000/employee/applications/{app_id}/upload-documents" class="btn">Upload Documents</a>
            </div>
            
            <p style="margin-top: 20px; font-size: 12px; color: #666;">
                <strong>Note:</strong> Please ensure all documents are clear, legible, and in PDF, DOC, or DOCX format. Each file should not exceed 5MB.
            </p>
            
            <p>If you have any questions or need assistance, please don't hesitate to contact us.</p>
            
            <div class="footer">
                <p>Best regards,<br>Recruitment Team</p>
            </div>
        </div>
    </div>
</body>
</html>"""
                
                emailer.send_mail(
                    app_dict['email'],
                    f"Document Request - {app_dict['title']}",
                    email_body,
                    html_body=html_body
                )
            except Exception as e:
                print(f"Error sending document request email: {e}")
                flash(f"Document request saved, but email sending failed: {str(e)}")
            
            return redirect(url_for("employer.application_detail", app_id=app_id))
            
        except Exception as e:
            flash(f"Error creating document request: {str(e)}")
            return render_template("employer/request_documents.html", application=app_dict, existing_request=existing_request)
    
    # GET request - show form
    requested_docs = []
    if existing_request:
        existing_dict = dict(existing_request)
        requested_docs = existing_dict.get('requested_documents', '').split(',')
    
    return render_template("employer/request_documents.html", application=app_dict, existing_request=existing_request, requested_docs=requested_docs)


@bp.route("/applications/<int:app_id>/send-selection", methods=["GET", "POST"])
def send_selection_mail(app_id):
    """Send selection mail with joining date and CTC"""
    guard = require_employer()
    if guard:
        return guard
    
    app_row = db.query_one(
        "SELECT applications.*, users.name as candidate_name, users.email, jobs.title "
        "FROM applications JOIN users ON users.id = applications.employee_id "
        "JOIN jobs ON jobs.id = applications.job_id "
        "WHERE applications.id = ?",
        (app_id,),
    )
    if not app_row:
        flash("Application not found.")
        return redirect(url_for("employer.dashboard"))
    
    app_dict = dict(app_row)
    
    if request.method == "POST":
        joining_date = request.form.get("joining_date")
        ctc = request.form.get("ctc")
        offer_details = request.form.get("offer_details", "")
        additional_info = request.form.get("additional_info", "")
        
        if not joining_date or not ctc:
            flash("Please provide joining date and CTC.")
            return render_template("employer/send_selection_mail.html", application=app_dict, app_id=app_id)
        
        # Create professional email
        email_body = f"""Dear {app_dict['candidate_name']},

🎉 CONGRATULATIONS! We are pleased to offer you the position of {app_dict['title']}.

We were impressed with your qualifications, assessment performance, and overall fit for our team. We believe you will be a valuable addition to our organization.

📋 OFFER DETAILS:

• Position: {app_dict['title']}
• Joining Date: {joining_date}
• CTC (Cost to Company): {ctc}
"""
        if offer_details:
            email_body += f"""
• Additional Offer Details:
{offer_details}
"""
        if additional_info:
            email_body += f"""

📝 ADDITIONAL INFORMATION:
{additional_info}
"""
        email_body += f"""

Please confirm your acceptance of this offer by replying to this email by [DATE]. If you have any questions or need clarification on any aspect of this offer, please don't hesitate to reach out to us.

We look forward to welcoming you to our team!

Best regards,
Recruitment Team"""
        
        # Create HTML version
        html_body = f"""
<!DOCTYPE html>
<html>
<head>
    <style>
        body {{ font-family: Arial, sans-serif; line-height: 1.6; color: #333; }}
        .container {{ max-width: 600px; margin: 0 auto; padding: 20px; }}
        .header {{ background: linear-gradient(135deg, #0f9d58 0%, #0d8047 100%); color: white; padding: 30px; border-radius: 8px 8px 0 0; text-align: center; }}
        .content {{ background: #f9f9f9; padding: 30px; border-radius: 0 0 8px 8px; }}
        .offer-box {{ background: white; padding: 20px; border-radius: 8px; margin: 20px 0; border-left: 4px solid #0f9d58; }}
        .info-box {{ background: #e8f5e9; padding: 15px; border-radius: 8px; margin: 15px 0; }}
        .footer {{ margin-top: 30px; padding-top: 20px; border-top: 2px solid #ddd; color: #666; }}
        h2 {{ margin: 0; }}
        ul {{ margin: 10px 0; padding-left: 20px; }}
        li {{ margin: 8px 0; }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h2>🎉 Congratulations!</h2>
            <p style="margin: 10px 0 0 0; font-size: 18px;">Job Offer - {app_dict['title']}</p>
        </div>
        <div class="content">
            <p>Dear <strong>{app_dict['candidate_name']}</strong>,</p>
            <p>We are pleased to offer you the position of <strong>{app_dict['title']}</strong>.</p>
            <p>We were impressed with your qualifications, assessment performance, and overall fit for our team. We believe you will be a valuable addition to our organization.</p>
            
            <div class="offer-box">
                <h3 style="margin-top: 0; color: #0f9d58;">📋 Offer Details</h3>
                <ul>
                    <li><strong>Position:</strong> {app_dict['title']}</li>
                    <li><strong>Joining Date:</strong> {joining_date}</li>
                    <li><strong>CTC (Cost to Company):</strong> {ctc}</li>
                </ul>
"""
        if offer_details:
            html_body += f"""
                <div style="margin-top: 15px;">
                    <strong>Additional Offer Details:</strong>
                    <p style="margin: 8px 0; white-space: pre-line;">{offer_details}</p>
                </div>
"""
        if additional_info:
            html_body += f"""
            </div>
            <div class="info-box">
                <h3 style="margin-top: 0; color: #2e7d32;">📝 Additional Information</h3>
                <p style="margin: 0; white-space: pre-line;">{additional_info}</p>
            </div>
"""
        else:
            html_body += "</div>"
        
        # Generate accept/reject links
        accept_link = f"http://localhost:5000/employee/offers/{app_id}/accept"
        reject_link = f"http://localhost:5000/employee/offers/{app_id}/reject"
        
        html_body += f"""
            <div style="margin-top: 30px; text-align: center;">
                <a href="{accept_link}" style="display: inline-block; background: linear-gradient(135deg, #0f9d58 0%, #0d8047 100%); color: white; padding: 15px 30px; text-decoration: none; border-radius: 8px; font-weight: bold; margin: 10px;">
                    ✅ Accept Offer
                </a>
                <a href="{reject_link}" style="display: inline-block; background: #d93025; color: white; padding: 15px 30px; text-decoration: none; border-radius: 8px; font-weight: bold; margin: 10px;">
                    ❌ Reject Offer
                </a>
            </div>
            <p style="margin-top: 20px;">Please use the buttons above to accept or reject this offer. If you have any questions or need clarification on any aspect of this offer, please don't hesitate to reach out to us.</p>
            
            <p>We look forward to welcoming you to our team!</p>
            
            <div class="footer">
                <p><strong>Best regards,</strong><br>Recruitment Team</p>
            </div>
        </div>
    </div>
</body>
</html>"""
        
        email_body += f"""

You can accept or reject this offer by visiting:
Accept: {accept_link}
Reject: {reject_link}

If you have any questions or need clarification on any aspect of this offer, please don't hesitate to reach out to us.
"""
        
        try:
            emailer.send_mail(
                app_dict['email'],
                f"Job Offer - {app_dict['title']}",
                email_body,
                html_body=html_body
            )
            # Store offer details and update application status
            db.execute(
                """UPDATE applications SET status = 'OFFER_SENT', 
                   offer_joining_date = ?, offer_ctc = ?, offer_details = ?, offer_additional_info = ?
                   WHERE id = ?""",
                (joining_date, ctc, offer_details, additional_info, app_id)
            )
            flash("Selection mail sent successfully! Waiting for candidate to accept the offer.")
        except Exception as e:
            flash(f"Failed to send email: {str(e)}")
        
        return redirect(url_for("employer.application_detail", app_id=app_id))
    
    return render_template("employer/send_selection_mail.html", application=app_dict, app_id=app_id)


@bp.route("/applications/<int:app_id>/send-further-rounds", methods=["GET", "POST"])
def send_further_rounds_mail(app_id):
    """Send mail for further rounds (online or offline)"""
    guard = require_employer()
    if guard:
        return guard
    
    app_row = db.query_one(
        "SELECT applications.*, users.name as candidate_name, users.email, jobs.title "
        "FROM applications JOIN users ON users.id = applications.employee_id "
        "JOIN jobs ON jobs.id = applications.job_id "
        "WHERE applications.id = ?",
        (app_id,),
    )
    if not app_row:
        flash("Application not found.")
        return redirect(url_for("employer.dashboard"))
    
    app_dict = dict(app_row)
    
    if request.method == "POST":
        # Only offline interviews are supported for further rounds
        interview_type = "offline"
        
        if interview_type == "offline":
            interview_date = request.form.get("interview_date", "").strip()
            interview_time = request.form.get("interview_time", "").strip()
            interview_place = request.form.get("interview_place", "")
            required_documents = request.form.get("required_documents", "")
            
            if not interview_date or not interview_time:
                flash("Please provide interview date and time.")
                return render_template("employer/send_further_rounds_mail.html", application=app_dict, app_id=app_id)
            
            email_body = f"""Dear {app_dict['candidate_name']},

We are pleased to inform you that you have been shortlisted for the next round of interviews for the position of {app_dict['title']}.

📋 INTERVIEW DETAILS:

• Interview Type: Offline (In-Person)
• Date: {interview_date}
• Time: {interview_time}
"""
            if interview_place:
                email_body += f"• Venue: {interview_place}\n"
            if required_documents:
                email_body += f"""
📄 REQUIRED DOCUMENTS:
{required_documents}
"""
            email_body += f"""

Please arrive 10-15 minutes before the scheduled time. If you have any questions or need to reschedule, please contact us at your earliest convenience.

We look forward to meeting you!

Best regards,
Recruitment Team"""
            
            # Create HTML version
            html_body = f"""
<!DOCTYPE html>
<html>
<head>
    <style>
        body {{ font-family: Arial, sans-serif; line-height: 1.6; color: #333; }}
        .container {{ max-width: 600px; margin: 0 auto; padding: 20px; }}
        .header {{ background: linear-gradient(135deg, #0f7bda 0%, #0d5fa8 100%); color: white; padding: 30px; border-radius: 8px 8px 0 0; text-align: center; }}
        .content {{ background: #f9f9f9; padding: 30px; border-radius: 0 0 8px 8px; }}
        .info-box {{ background: white; padding: 20px; border-radius: 8px; margin: 20px 0; border-left: 4px solid #0f7bda; }}
        .doc-box {{ background: #e3f2fd; padding: 15px; border-radius: 8px; margin: 15px 0; }}
        .footer {{ margin-top: 30px; padding-top: 20px; border-top: 2px solid #ddd; color: #666; }}
        ul {{ margin: 10px 0; padding-left: 20px; }}
        li {{ margin: 8px 0; }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h2 style="margin: 0;">🔄 Next Round Interview</h2>
            <p style="margin: 10px 0 0 0; font-size: 18px;">{app_dict['title']}</p>
        </div>
        <div class="content">
            <p>Dear <strong>{app_dict['candidate_name']}</strong>,</p>
            <p>We are pleased to inform you that you have been shortlisted for the next round of interviews for the position of <strong>{app_dict['title']}</strong>.</p>
            
            <div class="info-box">
                <h3 style="margin-top: 0; color: #0f7bda;">📋 Interview Details</h3>
                <ul>
                    <li><strong>Interview Type:</strong> Offline (In-Person)</li>
                    <li><strong>Date:</strong> {interview_date}</li>
                    <li><strong>Time:</strong> {interview_time}</li>
"""
            if interview_place:
                html_body += f"                    <li><strong>Venue:</strong> {interview_place}</li>\n"
            html_body += "                </ul>\n            </div>\n"
            
            if required_documents:
                html_body += f"""
            <div class="doc-box">
                <h3 style="margin-top: 0; color: #1565c0;">📄 Required Documents</h3>
                <p style="margin: 0; white-space: pre-line;">{required_documents}</p>
            </div>
"""
            
            html_body += f"""
            <p><strong>Important:</strong> Please arrive 10-15 minutes before the scheduled time. If you have any questions or need to reschedule, please contact us at your earliest convenience.</p>
            
            <p>We look forward to meeting you!</p>
            
            <div class="footer">
                <p><strong>Best regards,</strong><br>Recruitment Team</p>
            </div>
        </div>
    </div>
</body>
</html>"""
            
            try:
                emailer.send_mail(
                    app_dict['email'],
                    f"Next Round Interview - {app_dict['title']}",
                    email_body,
                    html_body=html_body
                )
                
                # Create interview record for offline interview to track it
                interview_datetime_str = f"{interview_date} {interview_time}"
                interview_datetime = datetime.strptime(interview_datetime_str, "%Y-%m-%d %H:%M")
                # Set expiry to 24 hours after interview time
                expiry_at = interview_datetime + timedelta(hours=24)
                expiry_at_str = expiry_at.strftime("%Y-%m-%d %H:%M:%S")
                
                notes_parts = [f"Offline interview"]
                if interview_place:
                    notes_parts.append(f"Venue: {interview_place}")
                if required_documents:
                    notes_parts.append(f"Required documents: {required_documents}")
                notes_text = " | ".join(notes_parts)
                
                # Create interview record without interview_link (indicates offline)
                try:
                    db.execute(
                        "INSERT INTO interviews (application_id, interview_date, token, notes, status, expiry_hours, expiry_at, num_questions) "
                        "VALUES (?, ?, ?, ?, 'SCHEDULED', ?, ?, ?)",
                        (app_id, interview_datetime_str, secrets.token_urlsafe(16), 
                         notes_text, 24, expiry_at_str, 0)
                    )
                except Exception:
                    try:
                        db.execute("ALTER TABLE interviews ADD COLUMN num_questions INTEGER DEFAULT 10")
                    except:
                        pass
                    db.execute(
                        "INSERT INTO interviews (application_id, interview_date, token, notes, status, expiry_hours, expiry_at, num_questions) "
                        "VALUES (?, ?, ?, ?, 'SCHEDULED', ?, ?, ?)",
                        (app_id, interview_datetime_str, secrets.token_urlsafe(16), 
                         notes_text, 24, expiry_at_str, 0)
                    )
                
                flash("Further rounds mail sent successfully!")
            except Exception as e:
                flash(f"Failed to send email: {str(e)}")
        
        return redirect(url_for("employer.application_detail", app_id=app_id))
    
    return render_template("employer/send_further_rounds_mail.html", application=app_dict, app_id=app_id)


@bp.route("/applications/<int:app_id>/reject", methods=["GET", "POST"])
def reject_application(app_id):
    guard = require_employer()
    if guard:
        return guard
    
    app_row = db.query_one(
        "SELECT applications.*, users.email, users.name as candidate_name, jobs.title "
        "FROM applications JOIN users ON users.id = applications.employee_id "
        "JOIN jobs ON jobs.id = applications.job_id "
        "WHERE applications.id = ?",
        (app_id,),
    )
    if not app_row:
        flash("Application not found.")
        return redirect(url_for("employer.dashboard"))
    
    app_dict = dict(app_row)
    
    # Check if already rejected
    if app_dict.get("status") == "REJECTED":
        flash("Application already rejected.")
        return redirect(url_for("employer.application_detail", app_id=app_id))
    
    if request.method == "POST":
        rejection_reason = request.form.get("rejection_reason", "We regret to inform you that your application does not meet our current requirements.")
        
        # Update application status
        db.execute(
            "UPDATE applications SET status = 'REJECTED' WHERE id = ?",
            (app_id,)
        )
        
        # Send rejection email to candidate
        email_body = f"""Dear {app_dict['candidate_name']},

Thank you for your interest in the position of {app_dict['title']}.

After careful consideration, we regret to inform you that we will not be moving forward with your application at this time.

Reason: {rejection_reason}

We appreciate the time you took to apply and wish you the best in your job search.

Best regards,
Recruitment Team
"""
        try:
            emailer.send_mail(
                app_dict['email'],
                f"Application Update - {app_dict['title']}",
                email_body
            )
            flash("Rejection email sent to candidate.")
        except Exception as e:
            flash(f"Rejection status updated but email failed: {str(e)}")
        
        return redirect(url_for("employer.application_detail", app_id=app_id))
    
    return render_template("employer/reject_application.html", application=app_dict, app_id=app_id)


def create_test_for_application(application_id, test_config_id, employee_email):
    token = secrets.token_urlsafe(16)
    expiry = (datetime.utcnow() + timedelta(hours=24)).isoformat()
    test_id = db.execute(
        "INSERT INTO tests (application_id, test_config_id, token, expiry_at, status) VALUES (?, ?, ?, ?, 'NOT_STARTED')",
        (application_id, test_config_id, token, expiry),
    )
    link = f"http://localhost:5000/tests/start/{token}"
    emailer.send_mail(employee_email, "Your test link", f"Please start your test: {link}")
    return test_id


@bp.route("/video/<int:test_id>")
def video(test_id):
    guard = require_employer()
    if guard:
        return guard
    chunks = db.query_all(
        "SELECT encrypted_blob, encryption_iv FROM proctor_videos WHERE test_id = ? ORDER BY chunk_index",
        (test_id,),
    )
    def stream():
        for c in chunks:
            decrypted = crypto.decrypt_bytes(c["encryption_iv"], c["encrypted_blob"])
            yield decrypted
    return Response(stream(), mimetype="video/webm")


@bp.route("/resume/<int:app_id>")
def download_resume(app_id):
    """Download resume for an application"""
    guard = require_employer()
    if guard:
        return guard
    
    # Get application resume path
    app_row = db.query_one(
        "SELECT application_resume_path FROM applications WHERE id = ?",
        (app_id,)
    )
    
    if not app_row:
        flash("Application not found.")
        return redirect(url_for("employer.dashboard"))
    
    app_dict = dict(app_row)
    resume_path = app_dict.get("application_resume_path")
    
    if not resume_path:
        flash("Resume not found for this application.")
        return redirect(url_for("employer.dashboard"))
    
    # Construct full path
    full_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), resume_path)
    
    if not os.path.exists(full_path):
        flash("Resume file not found.")
        return redirect(url_for("employer.dashboard"))
    
    return send_file(full_path, as_attachment=True)


@bp.route("/applications/<int:app_id>/documents/<int:doc_id>/download")
def download_document(app_id, doc_id):
    """Download an uploaded document for an application"""
    guard = require_employer()
    if guard:
        return guard
    
    employer_id = session.get("user_id")
    
    # Verify that this application belongs to the employer
    app_row = db.query_one(
        "SELECT applications.*, jobs.employer_id FROM applications JOIN jobs ON jobs.id = applications.job_id WHERE applications.id = ?",
        (app_id,)
    )
    
    if not app_row:
        flash("Application not found.")
        return redirect(url_for("employer.dashboard"))
    
    app_dict = dict(app_row)
    if app_dict.get("employer_id") != employer_id:
        flash("You don't have permission to access this document.")
        return redirect(url_for("employer.dashboard"))
    
    # Get the document
    doc_row = db.query_one(
        "SELECT * FROM document_uploads WHERE id = ? AND application_id = ?",
        (doc_id, app_id)
    )
    
    if not doc_row:
        flash("Document not found.")
        return redirect(url_for("employer.application_detail", app_id=app_id))
    
    doc_dict = dict(doc_row)
    file_path = doc_dict.get("file_path")
    
    if not file_path or not os.path.exists(file_path):
        flash("Document file not found.")
        return redirect(url_for("employer.application_detail", app_id=app_id))
    
    # Get the original filename for download
    file_name = doc_dict.get("file_name", f"document_{doc_id}")
    
    return send_file(file_path, as_attachment=True, download_name=file_name)


@bp.route("/applications/<int:app_id>/documents/<int:doc_id>/view")
def view_document(app_id, doc_id):
    """View an uploaded document in browser (for PDFs)"""
    guard = require_employer()
    if guard:
        return guard
    
    employer_id = session.get("user_id")
    
    # Verify that this application belongs to the employer
    app_row = db.query_one(
        "SELECT applications.*, jobs.employer_id FROM applications JOIN jobs ON jobs.id = applications.job_id WHERE applications.id = ?",
        (app_id,)
    )
    
    if not app_row:
        flash("Application not found.")
        return redirect(url_for("employer.dashboard"))
    
    app_dict = dict(app_row)
    if app_dict.get("employer_id") != employer_id:
        flash("You don't have permission to access this document.")
        return redirect(url_for("employer.dashboard"))
    
    # Get the document
    doc_row = db.query_one(
        "SELECT * FROM document_uploads WHERE id = ? AND application_id = ?",
        (doc_id, app_id)
    )
    
    if not doc_row:
        flash("Document not found.")
        return redirect(url_for("employer.application_detail", app_id=app_id))
    
    doc_dict = dict(doc_row)
    file_path = doc_dict.get("file_path")
    
    if not file_path or not os.path.exists(file_path):
        flash("Document file not found.")
        return redirect(url_for("employer.application_detail", app_id=app_id))
    
    # Determine MIME type based on file extension
    file_ext = os.path.splitext(file_path)[1].lower()
    mime_types = {
        '.pdf': 'application/pdf',
        '.doc': 'application/msword',
        '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    }
    mime_type = mime_types.get(file_ext, 'application/octet-stream')
    
    # For PDFs, show in browser; for others, download
    as_attachment = file_ext != '.pdf'
    
    return send_file(file_path, mimetype=mime_type, as_attachment=as_attachment)


@bp.route("/applications/<int:app_id>/interviews/<int:interview_id>/mark-attended", methods=["GET", "POST"])
def mark_offline_interview_attended(app_id, interview_id):
    """Mark offline interview as attended (COMPLETED) with assessment score"""
    guard = require_employer()
    if guard:
        return guard
    
    # Verify interview exists and belongs to this application
    interview_row = db.query_one(
        "SELECT * FROM interviews WHERE id = ? AND application_id = ?",
        (interview_id, app_id)
    )
    if not interview_row:
        flash("Interview not found.")
        return redirect(url_for("employer.application_detail", app_id=app_id))
    
    interview_dict = dict(interview_row)
    
    # Check if interview is offline (no interview_link)
    if interview_dict.get("interview_link"):
        flash("This action is only for offline interviews.")
        return redirect(url_for("employer.application_detail", app_id=app_id))
    
    # Get application and candidate details
    app_row = db.query_one(
        """SELECT applications.*, users.name as candidate_name, users.email, jobs.title 
           FROM applications 
           JOIN users ON users.id = applications.employee_id 
           JOIN jobs ON jobs.id = applications.job_id 
           WHERE applications.id = ?""",
        (app_id,)
    )
    if not app_row:
        flash("Application not found.")
        return redirect(url_for("employer.dashboard"))
    
    app_dict = dict(app_row)
    
    if request.method == "GET":
        # Show form to enter assessment score
        interview_date = interview_dict.get("interview_date", "")
        interview_dt = interview_date.split(' ') if ' ' in interview_date else [interview_date, '']
        date_str = interview_dt[0] if interview_dt else "N/A"
        time_str = interview_dt[1][:5] if len(interview_dt) > 1 and interview_dt[1] else "N/A"
        
        return render_template(
            "employer/mark_interview_attended.html",
            application=app_dict,
            interview=interview_dict,
            app_id=app_id,
            interview_id=interview_id,
            interview_date=date_str,
            interview_time=time_str
        )
    
    # POST: Process the score
    score = request.form.get("assessment_score")
    if not score:
        flash("Please enter an assessment score.")
        return redirect(url_for("employer.mark_offline_interview_attended", app_id=app_id, interview_id=interview_id))
    
    try:
        score = int(score)
        if score < 0 or score > 100:
            flash("Score must be between 0 and 100.")
            return redirect(url_for("employer.mark_offline_interview_attended", app_id=app_id, interview_id=interview_id))
    except ValueError:
        flash("Invalid score. Please enter a number between 0 and 100.")
        return redirect(url_for("employer.mark_offline_interview_attended", app_id=app_id, interview_id=interview_id))
    
    # Get or create test config
    default_config = db.query_one("SELECT id FROM test_configs LIMIT 1")
    if not default_config:
        # Create default test config
        config_id = db.execute(
            "INSERT INTO test_configs (duration_minutes, num_questions, passing_score, tab_switch_limit) VALUES (?, ?, ?, ?)",
            (60, interview_dict.get("num_questions", 10), 60, 3)
        )
    else:
        config_id = dict(default_config).get("id")
    
    # Create test record for this offline interview with the score
    test_token = secrets.token_urlsafe(16)
    interview_created_at = interview_dict.get("created_at")
    
    # Set expiry to 24 hours after interview creation (or now if not available)
    if interview_created_at:
        try:
            interview_created_dt = datetime.strptime(interview_created_at, "%Y-%m-%d %H:%M:%S")
            expiry_at = (interview_created_dt + timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
        except:
            expiry_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    else:
        expiry_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    # Create test with COMPLETED status and score
    # The created_at will be set automatically by SQLite (CURRENT_TIMESTAMP)
    # This will be after the interview's created_at, which is correct for time-window matching
    test_id = db.execute(
        "INSERT INTO tests (application_id, test_config_id, token, expiry_at, status, score) VALUES (?, ?, ?, ?, 'COMPLETED', ?)",
        (app_id, config_id, test_token, expiry_at, score)
    )
    
    # Update interview status to COMPLETED
    db.execute(
        "UPDATE interviews SET status = 'COMPLETED' WHERE id = ?",
        (interview_id,)
    )
    
    # Send email to candidate with score
    interview_date = interview_dict.get("interview_date", "")
    interview_dt = interview_date.split(' ') if ' ' in interview_date else [interview_date, '']
    date_str = interview_dt[0] if interview_dt else "N/A"
    time_str = interview_dt[1][:5] if len(interview_dt) > 1 and interview_dt[1] else "N/A"
    
    email_body = f"""Dear {app_dict['candidate_name']},

Thank you for attending the offline interview for the position of {app_dict['title']}.

✅ INTERVIEW CONFIRMATION:

• Interview Date: {date_str}
• Interview Time: {time_str}
• Assessment Score: {score}%
• Status: Completed

We appreciate your time and interest in this position. Our team will review your interview performance and get back to you soon with the next steps.

If you have any questions, please feel free to contact us.

Best regards,
Recruitment Team"""
    
    try:
        emailer.send_mail(
            app_dict['email'],
            f"Interview Confirmation - {app_dict['title']}",
            email_body
        )
        flash(f"Interview marked as attended with score {score}%. Email sent to candidate.", "success")
    except Exception as e:
        flash(f"Interview marked as attended with score {score}%, but email failed: {str(e)}", "warning")
    
    return redirect(url_for("employer.application_detail", app_id=app_id))


@bp.route("/applications/<int:app_id>/interviews/<int:interview_id>/mark-not-attended", methods=["POST"])
def mark_offline_interview_not_attended(app_id, interview_id):
    """Mark offline interview as not attended and reject application"""
    guard = require_employer()
    if guard:
        return guard
    
    # Verify interview exists and belongs to this application
    interview_row = db.query_one(
        "SELECT * FROM interviews WHERE id = ? AND application_id = ?",
        (interview_id, app_id)
    )
    if not interview_row:
        flash("Interview not found.")
        return redirect(url_for("employer.application_detail", app_id=app_id))
    
    interview_dict = dict(interview_row)
    
    # Check if interview is offline (no interview_link)
    if interview_dict.get("interview_link"):
        flash("This action is only for offline interviews.")
        return redirect(url_for("employer.application_detail", app_id=app_id))
    
    # Get application and candidate details
    app_row = db.query_one(
        """SELECT applications.*, users.name as candidate_name, users.email, jobs.title 
           FROM applications 
           JOIN users ON users.id = applications.employee_id 
           JOIN jobs ON jobs.id = applications.job_id 
           WHERE applications.id = ?""",
        (app_id,)
    )
    if not app_row:
        flash("Application not found.")
        return redirect(url_for("employer.dashboard"))
    
    app_dict = dict(app_row)
    
    # Update interview status to NOT_ATTENDED
    db.execute(
        "UPDATE interviews SET status = 'NOT_ATTENDED' WHERE id = ?",
        (interview_id,)
    )
    
    # Update application status to REJECTED
    db.execute(
        "UPDATE applications SET status = 'REJECTED' WHERE id = ?",
        (app_id,)
    )
    
    # Send email to candidate
    interview_date = interview_dict.get("interview_date", "")
    interview_dt = interview_date.split(' ') if ' ' in interview_date else [interview_date, '']
    date_str = interview_dt[0] if interview_dt else "N/A"
    time_str = interview_dt[1][:5] if len(interview_dt) > 1 and interview_dt[1] else "N/A"
    
    email_body = f"""Dear {app_dict['candidate_name']},

We regret to inform you that your application for the position of {app_dict['title']} has been closed.

❌ APPLICATION STATUS UPDATE:

• Interview Date: {date_str}
• Interview Time: {time_str}
• Attendance Status: Not Attended
• Application Status: Not Selected

Unfortunately, as you did not attend the scheduled interview, we are unable to proceed with your application at this time.

We appreciate your interest in our organization and wish you the best in your future endeavors.

If you have any questions or believe this is an error, please contact us.

Best regards,
Recruitment Team"""
    
    try:
        emailer.send_mail(
            app_dict['email'],
            f"Application Update - {app_dict['title']}",
            email_body
        )
        flash("Interview marked as not attended. Application rejected. Email sent to candidate.", "success")
    except Exception as e:
        flash(f"Interview marked as not attended and application rejected, but email failed: {str(e)}", "warning")
    
    return redirect(url_for("employer.application_detail", app_id=app_id))


@bp.route("/questions")
def questions():
    """List all questions in the database"""
    require_employer()
    
    # Get filter parameters
    domain_filter = request.args.get("domain", "")
    difficulty_filter = request.args.get("difficulty", "")
    search_query = request.args.get("search", "")
    
    # Build query
    query = "SELECT * FROM questions WHERE 1=1"
    params = []
    
    if domain_filter:
        query += " AND domain = ?"
        params.append(domain_filter)
    
    if difficulty_filter:
        query += " AND difficulty = ?"
        params.append(difficulty_filter)
    
    if search_query:
        query += " AND (question_text LIKE ? OR domain LIKE ?)"
        params.extend([f"%{search_query}%", f"%{search_query}%"])
    
    query += " ORDER BY domain, difficulty, id"
    
    all_questions = db.query_all(query, tuple(params))
    questions_list = [dict(q) for q in all_questions]
    
    # Get unique domains and difficulties for filter dropdowns
    domains = db.query_all("SELECT DISTINCT domain FROM questions ORDER BY domain")
    domain_list = [dict(d).get("domain") for d in domains if dict(d).get("domain")]
    
    return render_template("employer/questions.html", 
                         questions=questions_list,
                         domains=domain_list,
                         current_domain=domain_filter,
                         current_difficulty=difficulty_filter,
                         search_query=search_query)


@bp.route("/questions/new", methods=["GET", "POST"])
def add_question():
    """Add a new question"""
    require_employer()
    
    if request.method == "POST":
        domain = request.form.get("domain", "").strip()
        question_text = request.form.get("question_text", "").strip()
        option_a = request.form.get("option_a", "").strip()
        option_b = request.form.get("option_b", "").strip()
        option_c = request.form.get("option_c", "").strip()
        option_d = request.form.get("option_d", "").strip()
        correct_option = request.form.get("correct_option", "A").strip().upper()
        difficulty = request.form.get("difficulty", "Medium").strip()
        
        # Validation
        if not all([domain, question_text, option_a, option_b, option_c, option_d]):
            flash("All fields are required.", "error")
            return render_template("employer/add_question.html")
        
        if correct_option not in ["A", "B", "C", "D"]:
            flash("Correct option must be A, B, C, or D.", "error")
            return render_template("employer/add_question.html")
        
        if difficulty not in ["Easy", "Medium", "Hard"]:
            flash("Difficulty must be Easy, Medium, or Hard.", "error")
            return render_template("employer/add_question.html")
        
        # Check for duplicate question
        existing = db.query_one(
            "SELECT id FROM questions WHERE question_text = ?",
            (question_text,)
        )
        
        if existing:
            flash("A question with this text already exists.", "error")
            return render_template("employer/add_question.html")
        
        # Insert question
        try:
            db.execute(
                """INSERT INTO questions (domain, question_text, option_a, option_b, option_c, option_d, correct_option, difficulty)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (domain, question_text, option_a, option_b, option_c, option_d, correct_option, difficulty)
            )
            flash("Question added successfully!", "success")
            return redirect(url_for("employer.questions"))
        except Exception as e:
            flash(f"Error adding question: {str(e)}", "error")
            return render_template("employer/add_question.html")
    
    # GET request - show form
    domains = db.query_all("SELECT DISTINCT domain FROM questions ORDER BY domain")
    domain_list = [dict(d).get("domain") for d in domains if dict(d).get("domain")]
    # Add common domains if not present
    common_domains = [
        "Python", "JavaScript", "Java", "Web Development", "Database", "Programming", 
        "General", "Aptitude", "Reasoning", "English", "Machine Learning", 
        "Data Science", "DevOps", "Cloud Computing", "Frontend", "Backend", 
        "Full Stack", "Mobile Development", "Cybersecurity", "Networking", 
        "System Design", "Algorithms", "Data Structures", "React", "Node.js", 
        "Django", "Flask", "Spring", "Angular", "Vue.js", "SQL", "NoSQL", 
        "MongoDB", "PostgreSQL", "AWS", "Azure", "Docker", "Kubernetes", 
        "Git", "Linux", "Agile", "Scrum"
    ]
    for d in common_domains:
        if d not in domain_list:
            domain_list.append(d)
    domain_list.sort()
    
    return render_template("employer/add_question.html", domains=domain_list)


@bp.route("/questions/<int:question_id>/edit", methods=["GET", "POST"])
def edit_question(question_id):
    """Edit an existing question"""
    require_employer()
    
    question = db.query_one("SELECT * FROM questions WHERE id = ?", (question_id,))
    if not question:
        flash("Question not found.", "error")
        return redirect(url_for("employer.questions"))
    
    question_dict = dict(question)
    
    if request.method == "POST":
        domain = request.form.get("domain", "").strip()
        question_text = request.form.get("question_text", "").strip()
        option_a = request.form.get("option_a", "").strip()
        option_b = request.form.get("option_b", "").strip()
        option_c = request.form.get("option_c", "").strip()
        option_d = request.form.get("option_d", "").strip()
        correct_option = request.form.get("correct_option", "A").strip().upper()
        difficulty = request.form.get("difficulty", "Medium").strip()
        
        # Validation
        if not all([domain, question_text, option_a, option_b, option_c, option_d]):
            flash("All fields are required.", "error")
            return render_template("employer/edit_question.html", question=question_dict)
        
        if correct_option not in ["A", "B", "C", "D"]:
            flash("Correct option must be A, B, C, or D.", "error")
            return render_template("employer/edit_question.html", question=question_dict)
        
        if difficulty not in ["Easy", "Medium", "Hard"]:
            flash("Difficulty must be Easy, Medium, or Hard.", "error")
            return render_template("employer/edit_question.html", question=question_dict)
        
        # Check for duplicate question (excluding current question)
        existing = db.query_one(
            "SELECT id FROM questions WHERE question_text = ? AND id != ?",
            (question_text, question_id)
        )
        
        if existing:
            flash("A question with this text already exists.", "error")
            return render_template("employer/edit_question.html", question=question_dict)
        
        # Update question
        try:
            db.execute(
                """UPDATE questions SET domain = ?, question_text = ?, option_a = ?, option_b = ?, 
                   option_c = ?, option_d = ?, correct_option = ?, difficulty = ? WHERE id = ?""",
                (domain, question_text, option_a, option_b, option_c, option_d, correct_option, difficulty, question_id)
            )
            flash("Question updated successfully!", "success")
            return redirect(url_for("employer.questions"))
        except Exception as e:
            flash(f"Error updating question: {str(e)}", "error")
            return render_template("employer/edit_question.html", question=question_dict)
    
    # GET request - show form
    domains = db.query_all("SELECT DISTINCT domain FROM questions ORDER BY domain")
    domain_list = [dict(d).get("domain") for d in domains if dict(d).get("domain")]
    # Add common domains if not present
    common_domains = [
        "Python", "JavaScript", "Java", "Web Development", "Database", "Programming", 
        "General", "Aptitude", "Reasoning", "English", "Machine Learning", 
        "Data Science", "DevOps", "Cloud Computing", "Frontend", "Backend", 
        "Full Stack", "Mobile Development", "Cybersecurity", "Networking", 
        "System Design", "Algorithms", "Data Structures", "React", "Node.js", 
        "Django", "Flask", "Spring", "Angular", "Vue.js", "SQL", "NoSQL", 
        "MongoDB", "PostgreSQL", "AWS", "Azure", "Docker", "Kubernetes", 
        "Git", "Linux", "Agile", "Scrum"
    ]
    for d in common_domains:
        if d not in domain_list:
            domain_list.append(d)
    domain_list.sort()
    
    return render_template("employer/edit_question.html", question=question_dict, domains=domain_list)


@bp.route("/questions/<int:question_id>/delete", methods=["POST"])
def delete_question(question_id):
    """Delete a question"""
    require_employer()
    
    question = db.query_one("SELECT * FROM questions WHERE id = ?", (question_id,))
    if not question:
        flash("Question not found.", "error")
        return redirect(url_for("employer.questions"))
    
    # Check if question is used in any tests
    used_in_tests = db.query_one(
        "SELECT COUNT(*) as count FROM test_questions WHERE question_id = ?",
        (question_id,)
    )
    
    if used_in_tests and dict(used_in_tests).get("count", 0) > 0:
        flash("Cannot delete question. It is being used in assessment tests.", "error")
        return redirect(url_for("employer.questions"))
    
    try:
        db.execute("DELETE FROM questions WHERE id = ?", (question_id,))
        flash("Question deleted successfully!", "success")
    except Exception as e:
        flash(f"Error deleting question: {str(e)}", "error")
    
    return redirect(url_for("employer.questions"))

