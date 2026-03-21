import os
import sqlite3
import secrets
from datetime import datetime, timedelta
from flask import Flask, session, redirect, url_for, request, render_template, flash, send_file, g, abort, jsonify
from werkzeug.security import generate_password_hash, check_password_hash
import db
import config
from routes.admin import routes as admin_routes
from routes.employer import routes as employer_routes
from routes.employee import routes as employee_routes
from routes.exam import routes as exam_routes
from routes.proctoring import routes as proctoring_routes
from routes.ai_services import routes as ai_routes


from seed_questions import _seed_questions_if_needed


def create_app():
    app = Flask(__name__, static_folder="static", template_folder="templates")
    app.secret_key = config.SECRET_KEY

    @app.before_request
    def before_request():
        db.get_db()
        user_id = session.get("user_id")
        if user_id:
            row = db.query_one("SELECT status FROM users WHERE id = ?", (user_id,))
            if row and row["status"] == "BLOCKED" and request.endpoint not in ("logout", "login", "static"):
                flash("Account blocked. Contact admin.")
                return redirect(url_for("logout"))

    @app.teardown_appcontext
    def teardown(exception):
        db.close_db(exception)

    app.register_blueprint(admin_routes.bp)
    app.register_blueprint(employer_routes.bp)
    app.register_blueprint(employee_routes.bp)
    app.register_blueprint(exam_routes.bp)
    app.register_blueprint(proctoring_routes.bp)
    app.register_blueprint(ai_routes.bp)

    @app.route("/")
    def index():
        role = session.get("role")
        if role == "ADMIN":
            return redirect(url_for("admin.dashboard"))
        if role == "EMPLOYER":
            return redirect(url_for("employer.dashboard"))
        if role == "EMPLOYEE":
            return redirect(url_for("employee.dashboard"))
        return render_template("index.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            username = request.form.get("username")
            password = request.form.get("password")
            role = request.form.get("role")
            row = db.query_one("SELECT * FROM users WHERE username = ? AND role = ?", (username, role))
            if row and row["password_hash"]:
                try:
                    password_valid = check_password_hash(row["password_hash"], password)
                except ValueError as e:
                    # Handle scrypt hash incompatibility - rehash with pbkdf2
                    if "unsupported hash type scrypt" in str(e).lower():
                        new_hash = generate_password_hash(password, method='pbkdf2:sha256')
                        db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (new_hash, row["id"]))
                        password_valid = check_password_hash(new_hash, password)
                    else:
                        password_valid = False
                
                if password_valid:
                    # Check if account is blocked
                    if row["status"] == "BLOCKED":
                        flash("Your account has been blocked. Please contact the administrator.")
                        return render_template("login.html")
                    
                    # For employers, check verification status
                    if role == "EMPLOYER":
                        employer = db.query_one("SELECT verification_status FROM employers WHERE id = ?", (row["id"],))
                        if not employer or employer["verification_status"] != "APPROVED":
                            flash("Your account is waiting for admin approval. Please wait for approval before logging in.")
                            return render_template("login.html")
                    
                    session["user_id"] = row["id"]
                    session["role"] = row["role"]
                    return redirect(url_for("index"))
            flash("Invalid credentials.")
        return render_template("login.html")

    @app.route("/logout")
    def logout():
        session.clear()
        return redirect(url_for("index"))

    @app.route("/interviews/<token>", methods=["GET", "POST"])
    def interview_access(token):
        """Public route for assessment test links - shows instructions first"""
        
        # Get interview details
        interview_row = db.query_one(
            "SELECT interviews.*, jobs.title, employers.company_name, applications.employee_id, users.email "
            "FROM interviews JOIN applications ON applications.id = interviews.application_id "
            "JOIN jobs ON jobs.id = applications.job_id "
            "JOIN employers ON employers.id = jobs.employer_id "
            "JOIN users ON users.id = applications.employee_id "
            "WHERE interviews.token = ?",
            (token,)
        )
        
        if not interview_row:
            flash("Assessment test link not found or invalid.")
            return render_template("index.html")
        
        interview_dict = dict(interview_row)
        
        # Check if assessment test can be accessed (must be at or after scheduled time)
        interview_date_str = interview_dict.get("interview_date")
        is_not_ready = False
        if interview_date_str:
            try:
                # Parse the interview date/time
                if isinstance(interview_date_str, str):
                    if "T" in interview_date_str:
                        interview_datetime = datetime.fromisoformat(interview_date_str.replace("Z", "+00:00"))
                        if interview_datetime.tzinfo:
                            from datetime import timezone
                            interview_datetime = interview_datetime.astimezone(timezone.utc).replace(tzinfo=None)
                    else:
                        try:
                            interview_datetime = datetime.strptime(interview_date_str, "%Y-%m-%d %H:%M:%S")
                        except ValueError:
                            interview_datetime = datetime.strptime(interview_date_str, "%Y-%m-%d %H:%M")
                else:
                    interview_datetime = interview_date_str
                
                # Check if current time is before scheduled time
                current_time = datetime.now()
                if current_time < interview_datetime:
                    is_not_ready = True
                    time_remaining = interview_datetime - current_time
                    hours = int(time_remaining.total_seconds() // 3600)
                    minutes = int((time_remaining.total_seconds() % 3600) // 60)
                    interview_dict["scheduled_time"] = interview_datetime.strftime('%Y-%m-%d %H:%M')
                    interview_dict["time_remaining"] = f"{hours}h {minutes}m"
            except Exception as e:
                print(f"Error parsing interview date in interview_access: {e}")
        
        # Check if assessment test link has expired
        is_expired = False
        if interview_dict.get("expiry_at"):
            try:
                expiry_str = interview_dict["expiry_at"]
                if "T" in expiry_str:
                    expiry_dt = datetime.fromisoformat(expiry_str.replace("Z", "+00:00"))
                else:
                    expiry_dt = datetime.strptime(expiry_str, "%Y-%m-%d %H:%M:%S")
                if expiry_dt < datetime.utcnow():
                    is_expired = True
            except Exception:
                pass
        
        if is_not_ready:
            return render_template("interview/interview_not_ready.html", 
                                 interview=interview_dict,
                                 scheduled_time=interview_dict.get("scheduled_time", "N/A"),
                                 time_remaining=interview_dict.get("time_remaining", "N/A"))
        
        if is_expired:
            return render_template("interview/interview_expired.html", interview=interview_dict)
        
        # Check if user is logged in and it's their assessment test
        user_id = session.get("user_id")
        user_role = session.get("role")
        
        # If logged in as employee and it's their assessment test
        if user_id and user_role == "EMPLOYEE" and interview_dict.get("employee_id") == user_id:
            # Check if assessment test for THIS SPECIFIC INTERVIEW is already completed
            # Get the interview_id and check for test created for this specific interview
            interview_id = interview_dict.get("id")
            interview_created = interview_dict.get("created_at")
            application_id = interview_dict.get("application_id")
            
            # Find the test that belongs to THIS interview (created after this interview, before next interview)
            # First, get the next interview's creation time to limit the search window
            next_interview_row = db.query_one(
                "SELECT created_at FROM interviews WHERE application_id = ? AND created_at > ? ORDER BY created_at ASC LIMIT 1",
                (application_id, interview_created or "")
            )
            next_interview_created = dict(next_interview_row).get("created_at") if next_interview_row else None
            
            # Find test created after this interview, but before next interview (if exists)
            # IMPORTANT: Only match tests that were created AFTER this interview was created
            # and ensure we're not matching a test from a previous interview
            if interview_created:
                # Get all interviews for this application to determine which test belongs to which interview
                all_interviews_for_app = db.query_all(
                    "SELECT id, created_at FROM interviews WHERE application_id = ? ORDER BY created_at ASC",
                    (application_id,)
                )
                
                # Find the index of this interview
                current_interview_idx = None
                for idx, inv in enumerate(all_interviews_for_app):
                    if dict(inv).get("id") == interview_id:
                        current_interview_idx = idx
                        break
                
                # Find the test that belongs to THIS interview
                # Strategy: Get all tests, find the one created after this interview but before next interview
                # IMPORTANT: We need to exclude tests that belong to previous interviews
                if current_interview_idx is not None:
                    # Get all tests for this application to find which one belongs to this interview
                    all_tests = db.query_all(
                        "SELECT id, status, created_at FROM tests WHERE application_id = ? ORDER BY created_at ASC",
                        (application_id,)
                    )
                    
                    # Get the previous interview's created_at to find its test
                    previous_interview_created = None
                    previous_test_created = None
                    if current_interview_idx > 0:
                        previous_interview_dict = dict(all_interviews_for_app[current_interview_idx - 1])
                        previous_interview_created = previous_interview_dict.get("created_at")
                        # Find the test that belongs to the previous interview
                        # It should be created after previous interview, but before current interview
                        for test_item in all_tests:
                            test_item_dict = dict(test_item)
                            test_item_created = test_item_dict.get("created_at")
                            if test_item_created and previous_interview_created:
                                # Test belongs to previous interview if created after previous interview
                                # and before current interview (or before next interview if exists)
                                if test_item_created >= previous_interview_created and test_item_created < interview_created:
                                    previous_test_created = test_item_created
                                    break
                    
                    # Get the next interview's created_at to limit search
                    # CRITICAL: Only find tests that were created AFTER this interview was created
                    # AND that don't belong to a previous interview
                    if current_interview_idx + 1 < len(all_interviews_for_app):
                        next_interview_dict = dict(all_interviews_for_app[current_interview_idx + 1])
                        next_interview_created = next_interview_dict.get("created_at")
                        # Find test created AFTER this interview, but before next interview
                        # Exclude any test that was created before this interview (belongs to previous)
                        test_row = db.query_one(
                            "SELECT status FROM tests WHERE application_id = ? AND created_at > ? AND created_at < ? ORDER BY created_at ASC LIMIT 1",
                            (application_id, interview_created, next_interview_created)
                        )
                    else:
                        # This is the last interview, get test created AFTER this interview
                        # Exclude any test that was created before this interview
                        test_row = db.query_one(
                            "SELECT status FROM tests WHERE application_id = ? AND created_at > ? ORDER BY created_at ASC LIMIT 1",
                            (application_id, interview_created)
                        )
                else:
                    # Couldn't find interview index, fallback
                    test_row = None
            else:
                # No interview creation time, fallback to latest test (shouldn't happen)
                test_row = db.query_one(
                    "SELECT status FROM tests WHERE application_id = ? ORDER BY created_at DESC LIMIT 1",
                    (application_id,)
                )
            
            # Convert Row to dict if it exists
            if test_row:
                test_dict = dict(test_row)
                test_status = test_dict.get("status")
            else:
                test_status = None
            
            # Check if test is terminated or completed
            is_test_completed = False
            is_test_terminated = False
            
            if test_status == "TERMINATED":
                # Check if this termination is for THIS interview
                if interview_created:
                    if next_interview_created:
                        test_terminated_row = db.query_one(
                            "SELECT created_at FROM tests WHERE application_id = ? AND status = 'TERMINATED' AND created_at >= ? AND created_at < ? ORDER BY created_at ASC LIMIT 1",
                            (application_id, interview_created, next_interview_created)
                        )
                        if test_terminated_row:
                            is_test_terminated = True
                    else:
                        test_terminated_row = db.query_one(
                            "SELECT created_at FROM tests WHERE application_id = ? AND status = 'TERMINATED' AND created_at >= ? ORDER BY created_at ASC LIMIT 1",
                            (application_id, interview_created)
                        )
                        if test_terminated_row:
                            is_test_terminated = True
                else:
                    # If we found a terminated test, it's likely for this interview
                    is_test_terminated = True
            
            if test_status == "COMPLETED" and interview_created:
                # The test_row we found should be the one for this interview
                # But double-check by verifying the test was created after this interview
                # and before the next interview (if exists)
                if next_interview_created:
                    # There's a next interview - verify test is between this and next
                    test_created_row = db.query_one(
                        "SELECT created_at FROM tests WHERE application_id = ? AND status = 'COMPLETED' AND created_at >= ? AND created_at < ? ORDER BY created_at ASC LIMIT 1",
                        (application_id, interview_created, next_interview_created)
                    )
                    if test_created_row:
                        is_test_completed = True
                else:
                    # This is the last interview - test created after it means it's for this interview
                    test_created_row = db.query_one(
                        "SELECT created_at FROM tests WHERE application_id = ? AND status = 'COMPLETED' AND created_at >= ? ORDER BY created_at ASC LIMIT 1",
                        (application_id, interview_created)
                    )
                    if test_created_row:
                        is_test_completed = True
            
            if is_test_terminated:
                # Assessment was terminated - show terminated message
                return render_template("interview/interview_terminated.html", interview=interview_dict)
            
            if is_test_completed:
                # Assessment already submitted - show completion message
                return render_template("interview/interview_completed.html", interview=interview_dict)
            
            # Check if instructions have been viewed
            instructions_viewed = session.get(f"interview_instructions_{token}", False)
            
            if request.method == "POST" and request.form.get("action") == "acknowledge":
                # Mark instructions as viewed
                session[f"interview_instructions_{token}"] = True
                instructions_viewed = True
                # After acknowledging, redirect to equipment testing page
                return render_template("interview/test_equipment.html", interview=interview_dict)
            
            # Always show instructions page (even if already viewed) to allow starting the assessment
            return render_template("interview/interview_instructions.html", interview=interview_dict, token=token)
        
        # For non-logged-in users or other cases
        # Check if user has viewed instructions (stored in session)
        instructions_viewed = session.get(f"interview_instructions_{token}", False)
        
        if request.method == "POST" and request.form.get("action") == "acknowledge":
            # Mark instructions as viewed
            session[f"interview_instructions_{token}"] = True
            instructions_viewed = True
        
        if not instructions_viewed:
            # Show instructions page
            return render_template("interview/interview_instructions.html", interview=interview_dict, token=token)
        
        # Public access - show basic assessment test info
        return render_template("interview/interview_public.html", interview=interview_dict)

    @app.route("/assessment/start/<token>")
    def start_assessment(token):
        """Start the assessment test for an interview"""
        # Verify user is logged in as employee
        user_id = session.get("user_id")
        user_role = session.get("role")
        if not user_id or user_role != "EMPLOYEE":
            flash("Please log in as an employee to start the assessment test.", "error")
            return redirect(url_for("login"))
        
        # Get interview details
        interview_row = db.query_one(
            "SELECT interviews.*, applications.id as application_id, applications.job_id, jobs.title, employers.company_name "
            "FROM interviews JOIN applications ON applications.id = interviews.application_id "
            "JOIN jobs ON jobs.id = applications.job_id "
            "JOIN employers ON employers.id = jobs.employer_id "
            "WHERE interviews.token = ?",
            (token,)
        )
        
        if not interview_row:
            flash("Assessment test link not found.", "error")
            return redirect(url_for("index"))
        
        interview_dict = dict(interview_row)
        
        # Check if assessment can be started (must be at or after scheduled time)
        interview_date_str = interview_dict.get("interview_date")
        if interview_date_str:
            try:
                # Parse the interview date/time
                if isinstance(interview_date_str, str):
                    # Handle different datetime formats
                    if "T" in interview_date_str:
                        # ISO format with T separator
                        interview_datetime = datetime.fromisoformat(interview_date_str.replace("Z", "+00:00"))
                        if interview_datetime.tzinfo:
                            # Convert to local time if timezone-aware
                            from datetime import timezone
                            interview_datetime = interview_datetime.astimezone(timezone.utc).replace(tzinfo=None)
                    else:
                        # SQLite format: YYYY-MM-DD HH:MM:SS or YYYY-MM-DD HH:MM
                        try:
                            interview_datetime = datetime.strptime(interview_date_str, "%Y-%m-%d %H:%M:%S")
                        except ValueError:
                            interview_datetime = datetime.strptime(interview_date_str, "%Y-%m-%d %H:%M")
                else:
                    interview_datetime = interview_date_str
                
                # Check if current time is before scheduled time
                current_time = datetime.now()
                if current_time < interview_datetime:
                    # Calculate time remaining until assessment can start
                    time_remaining = interview_datetime - current_time
                    hours = int(time_remaining.total_seconds() // 3600)
                    minutes = int((time_remaining.total_seconds() % 3600) // 60)
                    
                    flash(f"Assessment cannot be started yet. Scheduled time: {interview_datetime.strftime('%Y-%m-%d %H:%M')}. Please wait {hours}h {minutes}m.", "error")
                    return render_template("interview/interview_not_ready.html", 
                                         interview=interview_dict, 
                                         scheduled_time=interview_datetime.strftime('%Y-%m-%d %H:%M'),
                                         time_remaining=f"{hours}h {minutes}m")
            except Exception as e:
                # If parsing fails, log error but allow continuation (graceful degradation)
                print(f"Error parsing interview date: {e}, interview_date_str: {interview_date_str}")
        
        # Verify this assessment test belongs to the logged-in employee
        application_id = interview_dict.get("application_id")
        application_row = db.query_one(
            "SELECT employee_id FROM applications WHERE id = ?",
            (application_id,)
        )
        if not application_row or dict(application_row).get("employee_id") != user_id:
            flash("You don't have access to this assessment test.", "error")
            return redirect(url_for("employee.dashboard"))
        
        # Get previously used question IDs for this application (to avoid repetition in 2nd round)
        previous_questions = db.query_all(
            """SELECT DISTINCT test_questions.question_id 
               FROM test_questions 
               JOIN tests ON tests.id = test_questions.test_id 
               WHERE tests.application_id = ?""",
            (application_id,)
        )
        used_question_ids = {dict(q).get("question_id") for q in previous_questions} if previous_questions else set()
        
        # Check if test already exists for THIS SPECIFIC INTERVIEW
        # Get the interview_id and check for test created for this specific interview
        interview_id = interview_dict.get("id")
        interview_created = interview_dict.get("created_at")
        
        # Find the test that belongs to THIS interview (created after this interview, before next interview)
        next_interview_row = db.query_one(
            "SELECT created_at FROM interviews WHERE application_id = ? AND created_at > ? ORDER BY created_at ASC LIMIT 1",
            (application_id, interview_created or "")
        )
        next_interview_created = dict(next_interview_row).get("created_at") if next_interview_row else None
        
        # Find test created after this interview, but before next interview (if exists)
        # IMPORTANT: Use > instead of >= to ensure we only match tests created AFTER the interview
        if interview_created:
            # Get all interviews for this application to determine which test belongs to which interview
            all_interviews_for_app = db.query_all(
                "SELECT id, created_at FROM interviews WHERE application_id = ? ORDER BY created_at ASC",
                (application_id,)
            )
            
            # Find the index of this interview
            current_interview_idx = None
            for idx, inv in enumerate(all_interviews_for_app):
                if dict(inv).get("id") == interview_id:
                    current_interview_idx = idx
                    break
            
            # Find the test that belongs to THIS interview
            # IMPORTANT: We need to exclude tests that belong to previous interviews
            if current_interview_idx is not None:
                # Get all tests for this application to find which one belongs to this interview
                all_tests = db.query_all(
                    "SELECT id, status, created_at FROM tests WHERE application_id = ? ORDER BY created_at ASC",
                    (application_id,)
                )
                
                # Get the previous interview's created_at to find its test
                previous_interview_created = None
                previous_test_created = None
                if current_interview_idx > 0:
                    previous_interview_dict = dict(all_interviews_for_app[current_interview_idx - 1])
                    previous_interview_created = previous_interview_dict.get("created_at")
                    # Find the test that belongs to the previous interview
                    # It should be created after previous interview, but before current interview
                    for test_item in all_tests:
                        test_item_dict = dict(test_item)
                        test_item_created = test_item_dict.get("created_at")
                        if test_item_created and previous_interview_created:
                            # Test belongs to previous interview if created after previous interview
                            # and before current interview
                            if test_item_created >= previous_interview_created and test_item_created < interview_created:
                                previous_test_created = test_item_created
                                break
                
                # Get the next interview's created_at to limit search
                # CRITICAL: Only find tests that were created AFTER this interview was created
                # AND that don't belong to a previous interview
                if current_interview_idx + 1 < len(all_interviews_for_app):
                    next_interview_dict = dict(all_interviews_for_app[current_interview_idx + 1])
                    next_interview_created = next_interview_dict.get("created_at")
                    # Find test created AFTER this interview, but before next interview
                    # Exclude any test that was created before this interview (belongs to previous)
                    existing_test = db.query_one(
                        "SELECT id, status FROM tests WHERE application_id = ? AND created_at > ? AND created_at < ? ORDER BY created_at ASC LIMIT 1",
                        (application_id, interview_created, next_interview_created)
                    )
                else:
                    # This is the last interview, get test created AFTER this interview
                    # Exclude any test that was created before this interview
                    existing_test = db.query_one(
                        "SELECT id, status FROM tests WHERE application_id = ? AND created_at > ? ORDER BY created_at ASC LIMIT 1",
                        (application_id, interview_created)
                    )
            else:
                # Couldn't find interview index, no test exists for this interview yet
                existing_test = None
        else:
            # No interview creation time, fallback to latest test (shouldn't happen)
            existing_test = db.query_one(
                "SELECT id, status FROM tests WHERE application_id = ? ORDER BY created_at DESC LIMIT 1",
                (application_id,)
            )
        
        if existing_test:
            test_dict = dict(existing_test)
            test_id = test_dict.get("id")
            test_status = test_dict.get("status")
            
            # If THIS interview's test is completed, redirect to completion page
            if test_status == "COMPLETED":
                return render_template("interview/interview_completed.html", interview=interview_dict)
            
            # If test is terminated, show terminated message
            if test_status == "TERMINATED":
                return render_template("interview/interview_terminated.html", interview=interview_dict)
            
            # If test exists but not started, get or create questions
            # Initialize all_questions to avoid UnboundLocalError
            all_questions = []
            
            if test_status == "NOT_STARTED":
                # Get job details for question selection
                job_id = interview_dict.get("job_id")
                job_row = db.query_one("SELECT required_skills FROM jobs WHERE id = ?", (job_id,))
                domain = dict(job_row).get("required_skills") if job_row else None
                
                # Get num_questions from interview if available, otherwise from test_config
                interview_num_questions = interview_dict.get("num_questions", None)
                if interview_num_questions:
                    num_questions = interview_num_questions
                else:
                    # Get from test config
                    test_config_row = db.query_one(
                        "SELECT test_config_id FROM tests WHERE id = ?",
                        (test_id,)
                    )
                    if test_config_row:
                        test_config_id = dict(test_config_row).get("test_config_id")
                        config_row = db.query_one(
                            "SELECT num_questions FROM test_configs WHERE id = ?",
                            (test_config_id,)
                        )
                        num_questions = dict(config_row).get("num_questions") if config_row else 10
                    else:
                        num_questions = 10
                
                # Pick questions - ensure unique selection based on num_questions
                # Distribution: 70% domain-related, 30% aptitude/reasoning/English
                questions = []
                
                num_domain_questions = int(num_questions * 0.7)
                num_non_domain_questions = num_questions - num_domain_questions
                
                # Get domain-specific questions (70%)
                domain_questions = []
                if domain:
                    # Exclude previously used questions
                    if used_question_ids and len(used_question_ids) > 0:
                        placeholders = ",".join(["?"] * len(used_question_ids))
                        domain_questions = db.query_all(
                            f"SELECT * FROM questions WHERE domain = ? AND id NOT IN ({placeholders}) ORDER BY RANDOM() LIMIT ?",
                            (domain, *list(used_question_ids), num_domain_questions)
                        )
                    else:
                        domain_questions = db.query_all(
                            "SELECT * FROM questions WHERE domain = ? ORDER BY RANDOM() LIMIT ?",
                            (domain, num_domain_questions)
                        )
                
                # Get non-domain questions: Aptitude, Reasoning, English (30%)
                non_domain_questions = []
                non_domain_domains = ["Aptitude", "Reasoning", "English"]
                
                if used_question_ids and len(used_question_ids) > 0:
                    placeholders = ",".join(["?"] * len(used_question_ids))
                    domain_placeholders = ",".join(["?"] * len(non_domain_domains))
                    non_domain_questions = db.query_all(
                        f"SELECT * FROM questions WHERE domain IN ({domain_placeholders}) AND id NOT IN ({placeholders}) ORDER BY RANDOM() LIMIT ?",
                        (*non_domain_domains, *list(used_question_ids), num_non_domain_questions)
                    )
                else:
                    domain_placeholders = ",".join(["?"] * len(non_domain_domains))
                    non_domain_questions = db.query_all(
                        f"SELECT * FROM questions WHERE domain IN ({domain_placeholders}) ORDER BY RANDOM() LIMIT ?",
                        (*non_domain_domains, num_non_domain_questions)
                    )
                
                # Combine questions and shuffle to ensure random order
                import random
                all_questions = [dict(q) for q in domain_questions] + [dict(q) for q in non_domain_questions]
                random.shuffle(all_questions)  # Randomize the order of questions
                
            # If we don't have enough questions, fill from other domains (excluding used ones)
            if len(all_questions) < num_questions:
                remaining = num_questions - len(all_questions)
                selected_ids = {q.get("id") for q in all_questions if q.get("id")}
                
                if used_question_ids and len(used_question_ids) > 0:
                    excluded_ids = used_question_ids.union(selected_ids)
                    if excluded_ids:
                        placeholders = ",".join(["?"] * len(excluded_ids))
                        additional = db.query_all(
                            f"SELECT * FROM questions WHERE id NOT IN ({placeholders}) ORDER BY RANDOM() LIMIT ?",
                            (*list(excluded_ids), remaining)
                        )
                    else:
                        additional = db.query_all(
                            "SELECT * FROM questions ORDER BY RANDOM() LIMIT ?",
                            (remaining,)
                        )
                else:
                    if selected_ids and len(selected_ids) > 0:
                        placeholders = ",".join(["?"] * len(selected_ids))
                        additional = db.query_all(
                            f"SELECT * FROM questions WHERE id NOT IN ({placeholders}) ORDER BY RANDOM() LIMIT ?",
                            (*list(selected_ids), remaining)
                        )
                    else:
                        additional = db.query_all(
                            "SELECT * FROM questions ORDER BY RANDOM() LIMIT ?",
                            (remaining,)
                        )
                all_questions.extend([dict(q) for q in additional])
                
                # Remove duplicates based on question ID
                seen_ids = set()
                unique_questions = []
                for q in all_questions:
                    q_id = q.get("id")
                    if q_id and q_id not in seen_ids:
                        seen_ids.add(q_id)
                        unique_questions.append(q)
                
                # Shuffle to ensure random order
                random.shuffle(unique_questions)
                
                # Select the requested number of unique questions
                questions = unique_questions[:num_questions] if unique_questions else []
                
                # If we still don't have enough unique questions, we'll use what we have
                # (This handles cases where there are fewer questions in DB than requested)
                
                # Store questions for this test
                for q in questions:
                    q_dict = dict(q)
                    db.execute(
                        "INSERT INTO test_questions (test_id, question_id) VALUES (?, ?)",
                        (test_id, q_dict.get("id"))
                    )
                
                # Update test status to IN_PROGRESS (do NOT update created_at - it's used for matching tests to interviews)
                current_status = test_dict.get("status")
                if current_status == "NOT_STARTED":
                    # First time starting - just update status, keep created_at as is
                    db.execute(
                        "UPDATE tests SET status = 'IN_PROGRESS' WHERE id = ?",
                        (test_id,)
                    )
                else:
                    # Already in progress, just ensure status is correct
                    db.execute("UPDATE tests SET status = 'IN_PROGRESS' WHERE id = ?", (test_id,))
        else:
            # Create a new test for this application
            # Get or create default test config
            default_config = db.query_one("SELECT id FROM test_configs LIMIT 1")
            if not default_config:
                # Create default test config
                config_id = db.execute(
                    "INSERT INTO test_configs (duration_minutes, num_questions, passing_score, tab_switch_limit) VALUES (?, ?, ?, ?)",
                    (60, 10, 60, 3)
                )
            else:
                config_id = dict(default_config).get("id")
            
            # Get num_questions from interview if available
            interview_num_questions = interview_dict.get("num_questions", 10)
            if not interview_num_questions:
                interview_num_questions = 10
            
            # Create or update test config with correct num_questions
            if default_config:
                # Update existing config with num_questions from interview
                db.execute(
                    "UPDATE test_configs SET num_questions = ? WHERE id = ?",
                    (interview_num_questions, config_id)
                )
            else:
                # Create new config with num_questions from interview
                config_id = db.execute(
                    "INSERT INTO test_configs (duration_minutes, num_questions, passing_score, tab_switch_limit) VALUES (?, ?, ?, ?)",
                    (60, interview_num_questions, 60, 3)
                )
            
            # Create test
            test_token = secrets.token_urlsafe(16)
            expiry_at = (datetime.utcnow() + timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")
            test_id = db.execute(
                "INSERT INTO tests (application_id, test_config_id, token, expiry_at, status) VALUES (?, ?, ?, ?, 'NOT_STARTED')",
                (application_id, config_id, test_token, expiry_at)
            )
            
            # Check if questions were already generated for this interview (when scheduled)
            interview_questions = []
            try:
                interview_questions_rows = db.query_all(
                    """SELECT questions.* FROM questions 
                       JOIN interview_questions ON interview_questions.question_id = questions.id 
                       WHERE interview_questions.interview_id = ?""",
                    (interview_id,)
                )
                interview_questions = [dict(q) for q in interview_questions_rows]
            except Exception:
                # interview_questions table doesn't exist yet, questions weren't pre-generated
                pass
            
            # If questions were pre-generated when scheduling, use those
            if interview_questions and len(interview_questions) >= interview_num_questions:
                # Use pre-generated questions
                questions = interview_questions[:interview_num_questions]
            else:
                # Questions weren't pre-generated, generate them now (fallback for old interviews)
                job_id = interview_dict.get("job_id")
                job_row = db.query_one("SELECT required_skills, description FROM jobs WHERE id = ?", (job_id,))
                domain = dict(job_row).get("required_skills") if job_row else None
                job_description = dict(job_row).get("description", "") if job_row else ""
                
                # Get previously used question IDs for this application (to avoid repetition in 2nd round)
                previous_questions = db.query_all(
                    """SELECT DISTINCT test_questions.question_id 
                       FROM test_questions 
                       JOIN tests ON tests.id = test_questions.test_id 
                       WHERE tests.application_id = ?""",
                    (application_id,)
                )
                used_question_ids = {dict(q).get("question_id") for q in previous_questions} if previous_questions else set()
                
                # Generate fresh questions using AI (or templates as fallback)
                try:
                    from services import ai_client
                    generated_questions = ai_client.generate_mcq_questions(
                        job_description=job_description,
                        required_skills=domain,
                        num_questions=interview_num_questions,
                        used_question_ids=used_question_ids
                    )
                    
                    # Store generated questions in database and use them
                    questions = []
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
                        
                        # Add to questions list (exclude if already used in previous rounds)
                        if question_id not in used_question_ids:
                            questions.append({
                                "id": question_id,
                                "domain": q.get("domain", "General"),
                                "question_text": q.get("question_text", ""),
                                "option_a": q.get("option_a", ""),
                                "option_b": q.get("option_b", ""),
                                "option_c": q.get("option_c", ""),
                                "option_d": q.get("option_d", ""),
                                "correct_option": q.get("correct_option", "A"),
                                "difficulty": q.get("difficulty", "Medium")
                            })
                    
                    # If we don't have enough unique questions, keep generating until we have enough
                    max_attempts = 5  # Prevent infinite loop
                    attempt = 0
                    while len(questions) < interview_num_questions and attempt < max_attempts:
                        remaining = interview_num_questions - len(questions)
                        from services import ai_client
                        additional = ai_client.generate_mcq_questions(
                            job_description=job_description,
                            required_skills=domain,
                            num_questions=remaining * 2  # Generate more to account for duplicates
                        )
                        for q in additional:
                            if len(questions) >= interview_num_questions:
                                break
                            existing = db.query_one(
                                "SELECT id FROM questions WHERE question_text = ? LIMIT 1",
                                (q.get("question_text", ""),)
                            )
                            if existing:
                                question_id = dict(existing).get("id")
                            else:
                                question_id = db.execute(
                                    """INSERT INTO questions (domain, question_text, option_a, option_b, option_c, option_d, correct_option, difficulty)
                                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                                    (q.get("domain", "General"), q.get("question_text", ""), 
                                     q.get("option_a", ""), q.get("option_b", ""), 
                                     q.get("option_c", ""), q.get("option_d", ""), 
                                     q.get("correct_option", "A"), q.get("difficulty", "Medium"))
                                )
                            # Check if already in our list or used in previous rounds
                            if question_id not in used_question_ids and question_id not in {q.get("id") for q in questions}:
                                questions.append({
                                    "id": question_id,
                                    "domain": q.get("domain", "General"),
                                    "question_text": q.get("question_text", ""),
                                    "option_a": q.get("option_a", ""),
                                    "option_b": q.get("option_b", ""),
                                    "option_c": q.get("option_c", ""),
                                    "option_d": q.get("option_d", ""),
                                    "correct_option": q.get("correct_option", "A"),
                                    "difficulty": q.get("difficulty", "Medium")
                                })
                        attempt += 1
                    
                    # If still not enough, fill with questions from database (excluding used ones)
                    if len(questions) < interview_num_questions:
                        remaining = interview_num_questions - len(questions)
                        used_ids_list = list(used_question_ids.union({q.get("id") for q in questions}))
                        if used_ids_list:
                            placeholders = ",".join(["?"] * len(used_ids_list))
                            db_questions = db.query_all(
                                f"SELECT * FROM questions WHERE id NOT IN ({placeholders}) ORDER BY RANDOM() LIMIT ?",
                                (*used_ids_list, remaining)
                            )
                        else:
                            db_questions = db.query_all(
                                "SELECT * FROM questions ORDER BY RANDOM() LIMIT ?",
                                (remaining,)
                            )
                        for q in db_questions:
                            if len(questions) >= interview_num_questions:
                                break
                            q_dict = dict(q)
                            if q_dict.get("id") not in used_question_ids and q_dict.get("id") not in {q.get("id") for q in questions}:
                                questions.append({
                                    "id": q_dict.get("id"),
                                    "domain": q_dict.get("domain", "General"),
                                    "question_text": q_dict.get("question_text", ""),
                                    "option_a": q_dict.get("option_a", ""),
                                    "option_b": q_dict.get("option_b", ""),
                                    "option_c": q_dict.get("option_c", ""),
                                    "option_d": q_dict.get("option_d", ""),
                                    "correct_option": q_dict.get("correct_option", "A"),
                                    "difficulty": q_dict.get("difficulty", "Medium")
                                })
                    
                    # Shuffle questions to ensure random order
                    import random
                    random.shuffle(questions)
                    questions = questions[:interview_num_questions]
                    
                except Exception as e:
                    print(f"Error generating fresh questions: {e}")
                    # Fallback: use existing questions from database
                    questions = []
                if domain:
                    domain_questions = db.query_all(
                        "SELECT * FROM questions WHERE domain = ? ORDER BY RANDOM() LIMIT ?",
                        (domain, int(interview_num_questions * 0.7))
                    )
                    questions.extend([dict(q) for q in domain_questions])
                
                non_domain_domains = ["Aptitude", "Reasoning", "English"]
                domain_placeholders = ",".join(["?"] * len(non_domain_domains))
                non_domain_questions = db.query_all(
                    f"SELECT * FROM questions WHERE domain IN ({domain_placeholders}) ORDER BY RANDOM() LIMIT ?",
                    (*non_domain_domains, interview_num_questions - len(questions))
                )
                questions.extend([dict(q) for q in non_domain_questions])
                # Shuffle questions to ensure random order
                import random
                random.shuffle(questions)
                questions = questions[:interview_num_questions]
            
            # Store questions for this test
            for q in questions:
                q_dict = dict(q)
                db.execute(
                    "INSERT INTO test_questions (test_id, question_id) VALUES (?, ?)",
                    (test_id, q_dict.get("id"))
                )
            
            # Update test status to IN_PROGRESS and set created_at as start time
            # This ensures created_at represents when the test actually started
            # Use strftime to ensure consistent format
            start_time_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            db.execute(
                "UPDATE tests SET status = 'IN_PROGRESS', created_at = ? WHERE id = ?",
                (start_time_str, test_id)
            )
        
        # Get all questions for this test
        all_questions = db.query_all(
            "SELECT questions.*, test_questions.id as test_question_id FROM test_questions "
            "JOIN questions ON questions.id = test_questions.question_id "
            "WHERE test_id = ? ORDER BY test_questions.id",
            (test_id,)
        )
        
        questions_list = [dict(q) for q in all_questions]
        
        # IMPORTANT: Re-query test info AFTER status update to get the updated created_at
        # Get test config for duration and calculate remaining time
        test_info_row = db.query_one(
            "SELECT test_configs.duration_minutes, tests.created_at, tests.status FROM tests "
            "JOIN test_configs ON test_configs.id = tests.test_config_id "
            "WHERE tests.id = ?",
            (test_id,)
        )
        
        if not test_info_row:
            duration_minutes = 60
            remaining_seconds = duration_minutes * 60
        else:
            test_info_dict = dict(test_info_row)
            duration_minutes = test_info_dict.get("duration_minutes") or 60
            test_status = test_info_dict.get("status")
            
            # Calculate remaining time based on when test started
            if test_status == "IN_PROGRESS":
                # Test already started - calculate remaining time
                created_at_str = test_info_dict.get("created_at")
                if created_at_str:
                    try:
                        # Parse the created_at timestamp (SQLite format: YYYY-MM-DD HH:MM:SS)
                        if isinstance(created_at_str, str):
                            # Remove microseconds if present
                            created_at_str = created_at_str.split('.')[0]
                            # Parse SQLite datetime format (SQLite uses local time, not UTC)
                            # Convert to datetime object
                            start_time = datetime.strptime(created_at_str, "%Y-%m-%d %H:%M:%S")
                        else:
                            start_time = created_at_str
                        
                        # Calculate elapsed time in seconds
                        # Use datetime.now() to match SQLite's datetime('now') which uses local time
                        now = datetime.now()
                        elapsed = now - start_time
                        elapsed_seconds = int(elapsed.total_seconds())
                        
                        # Calculate remaining time
                        total_seconds = duration_minutes * 60
                        remaining_seconds = max(0, total_seconds - elapsed_seconds)
                        
                        print(f"Test started at: {start_time}, Now: {now}, Elapsed: {elapsed_seconds}s, Remaining: {remaining_seconds}s")
                    except Exception as e:
                        # If parsing fails, use full duration
                        print(f"Error calculating remaining time: {e}, created_at_str: {created_at_str}")
                        remaining_seconds = duration_minutes * 60
                else:
                    remaining_seconds = duration_minutes * 60
            else:
                # Test not started yet, use full duration
                remaining_seconds = duration_minutes * 60
        
        return render_template(
            "interview/assessment_test.html",
            test_id=test_id,
            questions=questions_list,
            interview=interview_dict,
            duration_minutes=duration_minutes,
            remaining_seconds=remaining_seconds
        )

    @app.route("/assessment/submit/<int:test_id>", methods=["POST"])
    def submit_assessment(test_id):
        """Submit the assessment test"""
        from services import ai_client
        
        # Verify user is logged in
        user_id = session.get("user_id")
        if not user_id:
            flash("Please log in to submit the assessment.", "error")
            return redirect(url_for("login"))
        
        # Get test details
        test_row = db.query_one(
            "SELECT tests.*, applications.employee_id, applications.job_id, applications.id as application_id "
            "FROM tests JOIN applications ON applications.id = tests.application_id "
            "WHERE tests.id = ?",
            (test_id,)
        )
        
        if not test_row:
            flash("Test not found.", "error")
            return redirect(url_for("employee.dashboard"))
        
        test_dict = dict(test_row)
        
        # Verify this test belongs to the logged-in employee
        if test_dict.get("employee_id") != user_id:
            flash("You don't have access to this test.", "error")
            return redirect(url_for("employee.dashboard"))
        
        # Get questions and evaluate answers
        questions = db.query_all(
            "SELECT test_questions.id, questions.correct_option FROM test_questions "
            "JOIN questions ON questions.id = test_questions.question_id "
            "WHERE test_id = ?",
            (test_id,)
        )
        
        correct = 0
        total_answered = 0
        for q in questions:
            q_dict = dict(q)
            selected = request.form.get(f"q_{q_dict.get('id')}")
            # Save answer even if not selected (empty string)
            is_correct = 1 if selected and selected == q_dict.get("correct_option") else 0
            if selected:
                total_answered += 1
            if is_correct:
                correct += 1
            # Save all answers to database
            db.execute(
                "UPDATE test_questions SET selected_option = ?, is_correct = ? WHERE id = ?",
                (selected or "", is_correct, q_dict.get("id"))
            )
        
        # Calculate score (only for answered questions, or 0 if none answered)
        score = int(100 * correct / max(len(questions), 1)) if len(questions) > 0 else 0
        
        # Determine test status based on how it ended
        # Check if test was terminated or quit
        termination_event = db.query_one(
            "SELECT event_type FROM proctor_events WHERE test_id = ? AND event_type IN ('TERMINATED', 'QUIT') ORDER BY timestamp DESC LIMIT 1",
            (test_id,)
        )
        
        # Check if test was already terminated (don't override TERMINATED status)
        current_test_status = test_dict.get("status")
        if current_test_status == "TERMINATED":
            test_status = "TERMINATED"
        elif termination_event and dict(termination_event).get("event_type") == "TERMINATED":
            test_status = "TERMINATED"
        elif termination_event and dict(termination_event).get("event_type") == "QUIT":
            test_status = "COMPLETED"  # Quit is treated as completed with partial answers
        else:
            test_status = "COMPLETED"
        
        db.execute("UPDATE tests SET status = ?, score = ? WHERE id = ?", (test_status, score, test_id))
        
        # Update interview status - mark as COMPLETED if test is COMPLETED, TERMINATED if test is TERMINATED
        application_id = test_dict.get("application_id")
        test_created = test_dict.get("created_at")
        
        # Find the interview that this test belongs to (created before this test, but after previous interview)
        # Get all interviews for this application, ordered by creation time
        all_interviews = db.query_all(
            "SELECT id, created_at FROM interviews WHERE application_id = ? ORDER BY created_at ASC",
            (application_id,)
        )
        
        # Find the interview that was created just before this test
        matching_interview_id = None
        if test_created and all_interviews:
            for idx, interview in enumerate(all_interviews):
                interview_dict = dict(interview)
                interview_created = interview_dict.get("created_at")
                
                if interview_created and test_created >= interview_created:
                    # Check if there's a next interview
                    if idx + 1 < len(all_interviews):
                        next_interview = dict(all_interviews[idx + 1])
                        next_interview_created = next_interview.get("created_at")
                        # This test belongs to this interview if it's before the next interview
                        if next_interview_created and test_created < next_interview_created:
                            matching_interview_id = interview_dict.get("id")
                            break
                    else:
                        # This is the last interview, and test was created after it
                        matching_interview_id = interview_dict.get("id")
                        break
        
        # If we couldn't match by time, use the most recent interview (fallback)
        if not matching_interview_id and all_interviews:
            last_interview = dict(all_interviews[-1])
            matching_interview_id = last_interview.get("id")
        
        # Update only the matching interview's status - use the same status as the test
        if matching_interview_id:
            db.execute(
                "UPDATE interviews SET status = ? WHERE id = ?",
                (test_status, matching_interview_id)
            )
        
        # AI fit score and report
        employee = db.query_one("SELECT skills_text FROM employees WHERE id = ?", (test_dict.get("employee_id"),))
        job = db.query_one("SELECT description FROM jobs WHERE id = ?", (test_dict.get("job_id"),))
        emp_dict = dict(employee) if employee else {}
        job_dict = dict(job) if job else {}
        
        fit_score, summary = ai_client.compute_fit_score(
            emp_dict.get("skills_text") or "", 
            job_dict.get("description") or "", 
            score
        )
        db.execute(
            "UPDATE applications SET ai_fit_score = ?, ai_summary = ?, status = 'UNDER_REVIEW' WHERE id = ?",
            (fit_score, summary, application_id)
        )
        db.execute(
            "INSERT INTO ai_reports (application_id, fit_score, summary_text, test_performance) VALUES (?, ?, ?, ?)",
            (application_id, fit_score, summary, f"Score {score}%")
        )
        
        # Send auto-generated email with results to candidate
        from services import emailer
        emailer.send_assessment_results_email(test_id, score, fit_score, summary)
        
        # Redirect to results page instead of applications
        return redirect(url_for("assessment_results", test_id=test_id))

    @app.route("/assessment/results/<int:test_id>", methods=["GET", "POST"])
    def assessment_results(test_id):
        """Show assessment results with questions, answers, and feedback form"""
        user_id = session.get("user_id")
        if not user_id:
            flash("Please log in to view results.", "error")
            return redirect(url_for("login"))
        
        # Get test details
        test_row = db.query_one(
            "SELECT tests.*, applications.employee_id, applications.job_id, applications.id as application_id, "
            "jobs.title as job_title, employers.company_name, users.name as employee_name "
            "FROM tests JOIN applications ON applications.id = tests.application_id "
            "JOIN jobs ON jobs.id = applications.job_id "
            "JOIN employers ON employers.id = jobs.employer_id "
            "JOIN users ON users.id = applications.employee_id "
            "WHERE tests.id = ?",
            (test_id,)
        )
        
        if not test_row:
            flash("Test not found.", "error")
            return redirect(url_for("employee.dashboard"))
        
        test_dict = dict(test_row)
        
        # Verify this test belongs to the logged-in employee (for employees)
        role = session.get("role")
        if role == "EMPLOYEE" and test_dict.get("employee_id") != user_id:
            flash("You don't have access to this test.", "error")
            return redirect(url_for("employee.dashboard"))
        
        # Get all questions with answers
        questions = db.query_all(
            """SELECT test_questions.id as test_question_id, test_questions.selected_option, 
               test_questions.is_correct, test_questions.feedback,
               questions.id as question_id, questions.question_text, questions.option_a, 
               questions.option_b, questions.option_c, questions.option_d, 
               questions.correct_option, questions.difficulty, questions.domain
               FROM test_questions 
               JOIN questions ON questions.id = test_questions.question_id 
               WHERE test_questions.test_id = ? 
               ORDER BY test_questions.id""",
            (test_id,)
        )
        
        questions_list = []
        for q in questions:
            q_dict = dict(q)
            questions_list.append(q_dict)
        
        # Get existing feedback if any
        feedback_row = db.query_one(
            "SELECT * FROM test_feedback WHERE test_id = ?",
            (test_id,)
        )
        feedback_dict = dict(feedback_row) if feedback_row else None
        
        # Handle feedback submission
        if request.method == "POST" and role == "EMPLOYEE":
            overall_rating = request.form.get("overall_rating")
            difficulty_rating = request.form.get("difficulty_rating")
            clarity_rating = request.form.get("clarity_rating")
            relevance_rating = request.form.get("relevance_rating")
            comments = request.form.get("comments", "")
            suggestions = request.form.get("suggestions", "")
            
            # Save per-question feedback
            for q in questions_list:
                q_feedback = request.form.get(f"feedback_{q['test_question_id']}", "")
                if q_feedback:
                    db.execute(
                        "UPDATE test_questions SET feedback = ? WHERE id = ?",
                        (q_feedback, q['test_question_id'])
                    )
            
            # Save overall feedback
            if feedback_dict:
                db.execute(
                    """UPDATE test_feedback SET overall_rating = ?, difficulty_rating = ?, 
                       clarity_rating = ?, relevance_rating = ?, comments = ?, suggestions = ? 
                       WHERE test_id = ?""",
                    (overall_rating, difficulty_rating, clarity_rating, relevance_rating, 
                     comments, suggestions, test_id)
                )
            else:
                db.execute(
                    """INSERT INTO test_feedback 
                       (test_id, overall_rating, difficulty_rating, clarity_rating, 
                        relevance_rating, comments, suggestions) 
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (test_id, overall_rating, difficulty_rating, clarity_rating, 
                     relevance_rating, comments, suggestions)
                )
            
            flash("Feedback submitted successfully! Thank you for your input.", "success")
            return redirect(url_for("assessment_results", test_id=test_id))
        
        return render_template(
            "interview/assessment_results.html",
            test=test_dict,
            questions=questions_list,
            feedback=feedback_dict,
            role=role
        )

    @app.route("/assessment/terminate/<int:testId>", methods=["POST"])
    def terminate_assessment(testId):
        """Terminate an assessment test"""
        from flask import jsonify
        
        # Verify user is logged in
        user_id = session.get("user_id")
        if not user_id:
            return jsonify({"error": "Not authorized"}), 401
        
        # Get test details
        test_row = db.query_one(
            "SELECT tests.*, applications.employee_id FROM tests JOIN applications ON applications.id = tests.application_id WHERE tests.id = ?",
            (testId,)
        )
        
        if not test_row:
            return jsonify({"error": "Test not found"}), 404
        
        test_dict = dict(test_row)
        
        # Verify this test belongs to the logged-in employee
        if test_dict.get("employee_id") != user_id:
            return jsonify({"error": "Not authorized"}), 403
        
        # Save any pending answers from request if provided
        if request.is_json:
            data = request.get_json()
            answers = data.get("answers", {})
            if answers:
                for question_id, selected_option in answers.items():
                    # Get the correct option for this question
                    question_row = db.query_one(
                        "SELECT questions.correct_option FROM test_questions "
                        "JOIN questions ON questions.id = test_questions.question_id "
                        "WHERE test_questions.id = ?",
                        (question_id.replace("q_", ""),)
                    )
                    if question_row:
                        q_dict = dict(question_row)
                        is_correct = 1 if selected_option and selected_option == q_dict.get("correct_option") else 0
                        db.execute(
                            "UPDATE test_questions SET selected_option = ?, is_correct = ? WHERE id = ?",
                            (selected_option or "", is_correct, question_id.replace("q_", ""))
                        )
        
        # Update test status to TERMINATED
        db.execute("UPDATE tests SET status = 'TERMINATED' WHERE id = ?", (testId,))
        
        # Send termination email
        try:
            from services import emailer
            emailer.send_termination_email(testId, "Test terminated by system")
        except Exception as e:
            print(f"Error sending termination email: {e}")
        
        # Update interview status if exists
        application_id = test_dict.get("application_id")
        if application_id:
            interview_row = db.query_one(
                "SELECT id FROM interviews WHERE application_id = ?",
                (application_id,)
            )
            if interview_row:
                db.execute(
                    "UPDATE interviews SET status = 'TERMINATED' WHERE id = ?",
                    (dict(interview_row).get("id"),)
                )
        
        return jsonify({"status": "terminated"})

    def _migrate_database_schema():
        """Migrate database schema to add new tables if they don't exist"""
        try:
            # Check if document_requests table exists
            result = db.query_one(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='document_requests'"
            )
            if not result:
                # Create document_requests table
                db.execute("""
                    CREATE TABLE IF NOT EXISTS document_requests (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        application_id INTEGER NOT NULL,
                        requested_documents TEXT NOT NULL,
                        requested_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        status TEXT DEFAULT 'PENDING',
                        FOREIGN KEY (application_id) REFERENCES applications(id) ON DELETE CASCADE
                    )
                """)
                print("Created document_requests table")
            
            # Check if document_uploads table exists
            result = db.query_one(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='document_uploads'"
            )
            if not result:
                # Create document_uploads table
                db.execute("""
                    CREATE TABLE IF NOT EXISTS document_uploads (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        application_id INTEGER NOT NULL,
                        document_name TEXT NOT NULL,
                        file_path TEXT NOT NULL,
                        file_name TEXT NOT NULL,
                        file_size INTEGER,
                        uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        FOREIGN KEY (application_id) REFERENCES applications(id) ON DELETE CASCADE
                    )
                """)
                print("Created document_uploads table")
        except Exception as e:
            print(f"Error during database migration: {e}")

    @app.cli.command("init-db")
    def init_db_command():
        db.init_db()
        print("Database initialized.")

    # Ensure DB exists on first run
    if not os.path.exists(config.DATABASE_PATH):
        with app.app_context():
            db.init_db()
            # set default admin credentials username=admin, password=admin
            pwd = generate_password_hash("admin", method='pbkdf2:sha256')
            db.execute("UPDATE users SET password_hash = ?, username = 'admin' WHERE id = 1", (pwd,))
            # Seed questions if database is new
            _seed_questions_if_needed()
    else:
        with app.app_context():
            # Migrate database schema if needed
            _migrate_database_schema()
            # Seed questions if none exist
            _seed_questions_if_needed()

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=True)

