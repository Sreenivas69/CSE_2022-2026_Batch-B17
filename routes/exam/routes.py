import random
from datetime import datetime
from flask import Blueprint, render_template, request, redirect, url_for, session, flash, abort
import db
from services import ai_client

bp = Blueprint("exam", __name__)


def load_test_by_token(token):
    return db.query_one(
        "SELECT tests.*, applications.employee_id, applications.job_id, test_configs.num_questions, test_configs.duration_minutes "
        "FROM tests JOIN applications ON applications.id = tests.application_id "
        "JOIN test_configs ON test_configs.id = tests.test_config_id "
        "WHERE token = ?",
        (token,),
    )


@bp.route("/tests/start/<token>")
def start(token):
    test = load_test_by_token(token)
    if not test:
        return render_template("exam/test_expired.html", message="Invalid link.")
    if datetime.fromisoformat(test["expiry_at"]) < datetime.utcnow():
        return render_template("exam/test_expired.html", message="Link expired.")
    if test["status"] in ("COMPLETED", "TERMINATED"):
        return render_template("exam/test_expired.html", message="Test already finished.")
    return render_template("exam/exam_intro.html", token=token, test_id=test["id"])


def pick_questions(test_id, job_id, num_questions):
    job = db.query_one("SELECT required_skills, description FROM jobs WHERE id = ?", (job_id,))
    domain = dict(job).get("required_skills") if job else None
    job_description = dict(job).get("description", "") if job else ""
    
    # Get application_id to check for previously used questions
    application_row = db.query_one(
        "SELECT application_id FROM tests WHERE id = ?",
        (test_id,)
    )
    application_id = dict(application_row).get("application_id") if application_row else None
    
    # Get previously used question IDs for this application (to avoid repetition in 2nd round)
    used_question_ids = set()
    if application_id:
        previous_questions = db.query_all(
            """SELECT DISTINCT test_questions.question_id 
               FROM test_questions 
               JOIN tests ON tests.id = test_questions.test_id 
               WHERE tests.application_id = ? AND tests.id != ?""",
            (application_id, test_id)
        )
        used_question_ids = {dict(q).get("question_id") for q in previous_questions} if previous_questions else set()
    
    # Generate fresh questions using AI or templates
    try:
        generated_questions = ai_client.generate_mcq_questions(
            job_description=job_description,
            required_skills=domain,
            num_questions=num_questions
        )
        
        # Store and use generated questions
        questions = []
        for q in generated_questions:
            # Check if question exists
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
            
            # Exclude if already used in previous rounds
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
        
        questions = questions[:num_questions]
        
    except Exception as e:
        print(f"Error generating fresh questions: {e}")
        # Fallback: use existing questions from database
        questions = []
        if domain:
            domain_questions = db.query_all(
                "SELECT * FROM questions WHERE domain = ? ORDER BY RANDOM() LIMIT ?",
                (domain, int(num_questions * 0.7))
            )
            questions.extend([dict(q) for q in domain_questions])
        
        non_domain_domains = ["Aptitude", "Reasoning", "English"]
        domain_placeholders = ",".join(["?"] * len(non_domain_domains))
        non_domain_questions = db.query_all(
            f"SELECT * FROM questions WHERE domain IN ({domain_placeholders}) ORDER BY RANDOM() LIMIT ?",
            (*non_domain_domains, num_questions - len(questions))
        )
        questions.extend([dict(q) for q in non_domain_questions])
        questions = questions[:num_questions]
        
        # Shuffle questions to ensure random order
        import random
        random.shuffle(questions)
    
    # Store questions for this test
    for q in questions:
        db.execute(
            "INSERT INTO test_questions (test_id, question_id) VALUES (?, ?)", (test_id, q["id"])
        )
    return questions


@bp.route("/exam/<int:test_id>")
def exam_page(test_id):
    test = db.query_one(
        "SELECT tests.*, test_configs.duration_minutes, applications.job_id "
        "FROM tests JOIN test_configs ON test_configs.id = tests.test_config_id "
        "JOIN applications ON applications.id = tests.application_id "
        "WHERE tests.id = ?",
        (test_id,),
    )
    if not test:
        abort(404)
    if test["status"] == "NOT_STARTED":
        questions = pick_questions(test_id, test["job_id"], test["num_questions"])
        db.execute("UPDATE tests SET status = 'IN_PROGRESS' WHERE id = ?", (test_id,))
    else:
        questions = db.query_all(
            "SELECT questions.* FROM test_questions JOIN questions ON questions.id = test_questions.question_id WHERE test_id = ?",
            (test_id,),
        )
    return render_template("exam/exam_page.html", test=test, questions=questions)


@bp.route("/submit/<int:test_id>", methods=["POST"])
def submit(test_id):
    test = db.query_one(
        "SELECT tests.*, applications.employee_id, applications.job_id FROM tests "
        "JOIN applications ON applications.id = tests.application_id WHERE tests.id = ?",
        (test_id,),
    )
    if not test:
        abort(404)
    questions = db.query_all(
        "SELECT test_questions.id, questions.correct_option FROM test_questions "
        "JOIN questions ON questions.id = test_questions.question_id WHERE test_id = ?",
        (test_id,),
    )
    correct = 0
    for q in questions:
        selected = request.form.get(f"q_{q['id']}")
        is_correct = 1 if selected and selected == q["correct_option"] else 0
        if is_correct:
            correct += 1
        db.execute(
            "UPDATE test_questions SET selected_option = ?, is_correct = ? WHERE id = ?",
            (selected, is_correct, q["id"]),
        )
    score = int(100 * correct / max(len(questions), 1))
    db.execute("UPDATE tests SET status = 'COMPLETED', score = ? WHERE id = ?", (score, test_id))

    # AI fit score and report
    employee = db.query_one("SELECT skills_text FROM employees WHERE id = ?", (test["employee_id"],))
    job = db.query_one("SELECT description FROM jobs WHERE id = ?", (test["job_id"],))
    fit_score, summary = ai_client.compute_fit_score(
        employee["skills_text"] if employee else "", job["description"] if job else "", score
    )
    db.execute(
        "UPDATE applications SET ai_fit_score = ?, ai_summary = ?, status = 'UNDER_REVIEW' WHERE id = ?",
        (fit_score, summary, test["application_id"]),
    )
    db.execute(
        "INSERT INTO ai_reports (application_id, fit_score, summary_text, test_performance) VALUES (?, ?, ?, ?)",
        (test["application_id"], fit_score, summary, f"Score {score}"),
    )
    flash("Test submitted.")
    return redirect(url_for("employee.dashboard"))




