from flask import Blueprint, render_template, request, redirect, url_for, session, flash, Response
from werkzeug.security import generate_password_hash
import db
from services import crypto

bp = Blueprint("admin", __name__, url_prefix="/admin")


def require_admin():
    if session.get("role") != "ADMIN":
        return redirect(url_for("login"))
    return None


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username")
        password = request.form.get("password")
        row = db.query_one("SELECT * FROM users WHERE username = ? AND role = 'ADMIN'", (username,))
        if row and row["password_hash"]:
            from werkzeug.security import check_password_hash

            try:
                if check_password_hash(row["password_hash"], password):
                    session["user_id"] = row["id"]
                    session["role"] = "ADMIN"
                    return redirect(url_for("admin.dashboard"))
            except ValueError as e:
                # Handle scrypt hash incompatibility - rehash with pbkdf2
                if "unsupported hash type scrypt" in str(e).lower():
                    # Rehash the password with pbkdf2 and update database
                    new_hash = generate_password_hash(password, method='pbkdf2:sha256')
                    db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (new_hash, row["id"]))
                    # Now try login again
                    if check_password_hash(new_hash, password):
                        session["user_id"] = row["id"]
                        session["role"] = "ADMIN"
                        return redirect(url_for("admin.dashboard"))
        flash("Invalid admin credentials.")
    return render_template("admin/admin_login.html")


@bp.route("/set_password", methods=["POST"])
def set_password():
    # Simple endpoint to reset admin password when logged in as admin.
    guard = require_admin()
    if guard:
        return guard
    new_password = request.form.get("new_password")
    if new_password:
        hash_pw = generate_password_hash(new_password, method='pbkdf2:sha256')
        db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_pw, session["user_id"]))
        flash("Password updated.")
    return redirect(url_for("admin.dashboard"))


@bp.route("/dashboard")
def dashboard():
    guard = require_admin()
    if guard:
        return guard
    
    # Test statistics
    tests_today = db.query_one("SELECT COUNT(*) as c FROM tests WHERE date(created_at) = date('now')")
    violations = db.query_one("SELECT COUNT(*) as c FROM proctor_events WHERE timestamp >= datetime('now','-1 day')")
    terminated = db.query_one("SELECT COUNT(*) as c FROM tests WHERE status = 'TERMINATED'")
    active_tests = db.query_one("SELECT COUNT(*) as c FROM tests WHERE status = 'IN_PROGRESS'")
    completed_tests = db.query_one("SELECT COUNT(*) as c FROM tests WHERE status = 'COMPLETED'")
    not_started_tests = db.query_one("SELECT COUNT(*) as c FROM tests WHERE status = 'NOT_STARTED'")
    total_tests = db.query_one("SELECT COUNT(*) as c FROM tests")
    avg_score = db.query_one("SELECT AVG(score) as a FROM tests WHERE score IS NOT NULL")
    
    # User statistics
    blocked = db.query_one("SELECT COUNT(*) as c FROM users WHERE status = 'BLOCKED'")
    total_employers = db.query_one("SELECT COUNT(*) as c FROM users WHERE role = 'EMPLOYER'")
    pending_employers = db.query_one("SELECT COUNT(*) as c FROM employers WHERE verification_status = 'PENDING'")
    approved_employers = db.query_one("SELECT COUNT(*) as c FROM employers WHERE verification_status = 'APPROVED'")
    total_employees = db.query_one("SELECT COUNT(*) as c FROM users WHERE role = 'EMPLOYEE'")
    active_employees = db.query_one("SELECT COUNT(*) as c FROM users WHERE role = 'EMPLOYEE' AND status = 'ACTIVE'")
    
    # Application statistics
    total_applications = db.query_one("SELECT COUNT(*) as c FROM applications")
    shortlisted = db.query_one("SELECT COUNT(*) as c FROM applications WHERE status IN ('SHORTLISTED', 'SELECTED')")
    selected = db.query_one("SELECT COUNT(*) as c FROM applications WHERE status = 'SELECTED'")
    under_review = db.query_one("SELECT COUNT(*) as c FROM applications WHERE status = 'UNDER_REVIEW'")
    
    # Interview statistics
    total_interviews = db.query_one("SELECT COUNT(*) as c FROM interviews")
    scheduled_interviews = db.query_one("SELECT COUNT(*) as c FROM interviews WHERE status = 'SCHEDULED'")
    
    # Job statistics
    total_jobs = db.query_one("SELECT COUNT(*) as c FROM jobs")
    
    return render_template(
        "admin/admin_dashboard.html",
        tests_today=(tests_today["c"] if tests_today else 0),
        violations=(violations["c"] if violations else 0),
        terminated=(terminated["c"] if terminated else 0),
        blocked=(blocked["c"] if blocked else 0),
        total_employers=(total_employers["c"] if total_employers else 0),
        pending_employers=(pending_employers["c"] if pending_employers else 0),
        approved_employers=(approved_employers["c"] if approved_employers else 0),
        total_employees=(total_employees["c"] if total_employees else 0),
        active_employees=(active_employees["c"] if active_employees else 0),
        active_tests=(active_tests["c"] if active_tests else 0),
        completed_tests=(completed_tests["c"] if completed_tests else 0),
        not_started_tests=(not_started_tests["c"] if not_started_tests else 0),
        total_tests=(total_tests["c"] if total_tests else 0),
        avg_score=round(avg_score["a"], 1) if avg_score and avg_score["a"] is not None else 0,
        total_applications=(total_applications["c"] if total_applications else 0),
        shortlisted=(shortlisted["c"] if shortlisted else 0),
        selected=(selected["c"] if selected else 0),
        under_review=(under_review["c"] if under_review else 0),
        total_interviews=(total_interviews["c"] if total_interviews else 0),
        scheduled_interviews=(scheduled_interviews["c"] if scheduled_interviews else 0),
        total_jobs=(total_jobs["c"] if total_jobs else 0),
    )


@bp.route("/companies", methods=["GET", "POST"])
def companies():
    guard = require_admin()
    if guard:
        return guard
    if request.method == "POST":
        employer_id = request.form.get("employer_id")
        action = request.form.get("action")
        if action == "approve":
            db.execute("UPDATE employers SET verification_status = 'APPROVED' WHERE id = ?", (employer_id,))
            db.execute("UPDATE users SET status = 'ACTIVE' WHERE id = ?", (employer_id,))
            flash("Employer approved successfully.")
        elif action == "block":
            db.execute("UPDATE users SET status = 'BLOCKED' WHERE id = ?", (employer_id,))
            flash("Employer blocked successfully.")
        elif action == "unblock":
            db.execute("UPDATE users SET status = 'ACTIVE' WHERE id = ?", (employer_id,))
            flash("Employer unblocked successfully.")
        return redirect(url_for("admin.companies"))
    employers = db.query_all(
        "SELECT users.id, users.name, users.email, users.status, employers.company_name, employers.verification_status "
        "FROM users JOIN employers ON users.id = employers.id ORDER BY employers.verification_status, users.name"
    )
    return render_template("admin/admin_companies.html", employers=employers)


@bp.route("/employees", methods=["GET", "POST"])
def employees():
    guard = require_admin()
    if guard:
        return guard
    if request.method == "POST":
        employee_id = request.form.get("employee_id")
        action = request.form.get("action")
        if action == "block":
            db.execute("UPDATE users SET status = 'BLOCKED' WHERE id = ?", (employee_id,))
        if action == "unblock":
            db.execute("UPDATE users SET status = 'ACTIVE' WHERE id = ?", (employee_id,))
    employees = db.query_all(
        "SELECT users.id, users.name, users.email, users.status, employees.domain "
        "FROM users JOIN employees ON users.id = employees.id"
    )
    return render_template("admin/admin_employees.html", employees=employees)


@bp.route("/proctoring_sessions")
def proctoring_sessions():
    guard = require_admin()
    if guard:
        return guard
    sessions = db.query_all(
        "SELECT tests.id, applications.job_id, tests.status, tests.score, tests.created_at, "
        "(SELECT COUNT(*) FROM proctor_events WHERE test_id = tests.id) as events_count, "
        "(SELECT COUNT(*) FROM proctor_videos WHERE test_id = tests.id) as video_chunks_count, "
        "jobs.title as job_title, users.name as employee_name, users.email as employee_email "
        "FROM tests JOIN applications ON applications.id = tests.application_id "
        "JOIN jobs ON jobs.id = applications.job_id "
        "JOIN users ON users.id = applications.employee_id "
        "ORDER BY tests.id DESC"
    )
    # Convert Row objects to dicts for easier template access
    sessions_list = [dict(s) for s in sessions]
    return render_template("admin/admin_proctoring_sessions.html", sessions=sessions_list)


@bp.route("/video/<int:test_id>")
def video(test_id):
    """Stream decrypted video for a test (direct download)"""
    guard = require_admin()
    if guard:
        return guard
    chunks = db.query_all(
        "SELECT encrypted_blob, encryption_iv FROM proctor_videos WHERE test_id = ? ORDER BY chunk_index",
        (test_id,),
    )
    if not chunks:
        flash("No video recorded for this test.", "info")
        return redirect(url_for("admin.proctoring_sessions"))
    
    def stream():
        for c in chunks:
            c_dict = dict(c)
            decrypted = crypto.decrypt_bytes(c_dict["encryption_iv"], c_dict["encrypted_blob"])
            yield decrypted
    
    return Response(stream(), mimetype="video/webm", headers={
        "Content-Disposition": f"attachment; filename=test_{test_id}_video.webm"
    })


@bp.route("/video_player/<int:test_id>")
def video_player(test_id):
    """Video player page for viewing recorded assessment video"""
    guard = require_admin()
    if guard:
        return guard
    
    # Get test details
    test_row = db.query_one(
        "SELECT tests.*, applications.job_id, jobs.title as job_title, users.name as employee_name "
        "FROM tests JOIN applications ON applications.id = tests.application_id "
        "JOIN jobs ON jobs.id = applications.job_id "
        "JOIN users ON users.id = applications.employee_id "
        "WHERE tests.id = ?",
        (test_id,)
    )
    
    if not test_row:
        flash("Test not found.", "error")
        return redirect(url_for("admin.proctoring_sessions"))
    
    test_dict = dict(test_row)
    
    # Check if video exists
    video_chunks = db.query_one(
        "SELECT COUNT(*) as count FROM proctor_videos WHERE test_id = ?",
        (test_id,)
    )
    
    has_video = video_chunks and dict(video_chunks).get("count", 0) > 0
    
    return render_template("admin/admin_video_player.html", test=test_dict, test_id=test_id, has_video=has_video)


@bp.route("/analytics")
def analytics():
    guard = require_admin()
    if guard:
        return guard
    start = request.args.get("start_date")
    end = request.args.get("end_date")
    status = request.args.get("status")

    where_clauses = []
    params = []
    if start:
        where_clauses.append("date(tests.created_at) >= date(?)")
        params.append(start)
    if end:
        where_clauses.append("date(tests.created_at) <= date(?)")
        params.append(end)
    if status and status != "ALL":
        where_clauses.append("tests.status = ?")
        params.append(status)
    where_sql = " WHERE " + " AND ".join(where_clauses) if where_clauses else ""

    tests_count = db.query_one(f"SELECT COUNT(*) as c FROM tests{where_sql}", params)
    avg_score = db.query_one(f"SELECT AVG(score) as a FROM tests{where_sql}", params)

    term_clauses = where_clauses + ["tests.status = 'TERMINATED'"]
    term_params = list(params)
    term_sql = " WHERE " + " AND ".join(term_clauses) if term_clauses else ""
    terminated_count = db.query_one(f"SELECT COUNT(*) as c FROM tests{term_sql}", term_params)

    viol_sql = (
        "SELECT COUNT(*) as c FROM proctor_events "
        "JOIN tests ON tests.id = proctor_events.test_id"
        + ( " WHERE " + " AND ".join(where_clauses) if where_clauses else "")
    )
    violations = db.query_one(viol_sql, params)

    top_jobs = db.query_all(
        "SELECT jobs.title, COUNT(tests.id) as test_count, AVG(tests.score) as avg_score "
        "FROM tests JOIN applications ON applications.id = tests.application_id "
        "JOIN jobs ON jobs.id = applications.job_id "
        + (where_sql + " " if where_sql else " ") +
        "GROUP BY jobs.title ORDER BY test_count DESC LIMIT 5",
        params,
    )

    daily = db.query_all(
        "SELECT date(tests.created_at) as day, COUNT(*) as count, AVG(score) as avg_score "
        f"FROM tests{where_sql} GROUP BY day ORDER BY day DESC LIMIT 14",
        params,
    )

    # Status breakdown for pie chart
    status_breakdown = db.query_all(
        f"SELECT status, COUNT(*) as count FROM tests{where_sql} GROUP BY status",
        params,
    )

    return render_template(
        "admin/admin_analytics.html",
        tests_count=tests_count["c"] if tests_count else 0,
        avg_score=round(avg_score["a"], 1) if avg_score and avg_score["a"] is not None else 0,
        terminated_count=terminated_count["c"] if terminated_count else 0,
        violations=violations["c"] if violations else 0,
        top_jobs=top_jobs,
        daily=daily,
        status_breakdown=status_breakdown,
        start=start or "",
        end=end or "",
        status=status or "ALL",
    )

