PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    role TEXT NOT NULL CHECK (role IN ('ADMIN','EMPLOYER','EMPLOYEE')),
    username TEXT UNIQUE,
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    name TEXT NOT NULL,
    phone TEXT,
    status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','BLOCKED'))
);

CREATE TABLE IF NOT EXISTS employers (
    id INTEGER PRIMARY KEY,
    company_name TEXT,
    address TEXT,
    website TEXT,
    verification_status TEXT NOT NULL DEFAULT 'PENDING',
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS employees (
    id INTEGER PRIMARY KEY,
    domain TEXT,
    resume_path_or_blob TEXT,
    experience TEXT,
    skills_text TEXT,
    FOREIGN KEY (id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employer_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    description TEXT,
    required_skills TEXT,
    experience_level TEXT,
    location TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    test_config_id INTEGER,
    -- New job posting fields
    seniority_level TEXT,
    department_team TEXT,
    reporting_manager TEXT,
    work_arrangement TEXT,
    employment_type TEXT,
    work_schedule TEXT,
    company_overview TEXT,
    role_summary TEXT,
    key_responsibilities TEXT,
    required_education TEXT,
    required_technical_skills TEXT,
    required_soft_skills TEXT,
    preferred_skills TEXT,
    salary_range TEXT,
    benefits TEXT,
    application_materials TEXT,
    hiring_process TEXT,
    application_deadline TEXT,
    contact_info TEXT,
    FOREIGN KEY (employer_id) REFERENCES employers(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS test_configs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    duration_minutes INTEGER,
    num_questions INTEGER,
    difficulty_mix TEXT,
    proctoring_enabled INTEGER DEFAULT 1,
    passing_score INTEGER,
    tab_switch_limit INTEGER DEFAULT 3
);

CREATE TABLE IF NOT EXISTS questions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    domain TEXT,
    question_text TEXT,
    option_a TEXT,
    option_b TEXT,
    option_c TEXT,
    option_d TEXT,
    correct_option TEXT,
    difficulty TEXT,
    created_by INTEGER
);

CREATE TABLE IF NOT EXISTS applications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL,
    employee_id INTEGER NOT NULL,
    applied_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    status TEXT NOT NULL DEFAULT 'APPLIED',
    ai_fit_score INTEGER,
    ai_summary TEXT,
    -- Application detail fields
    application_experience TEXT,
    application_skills TEXT,
    application_location TEXT,
    application_education TEXT,
    application_cover_letter TEXT,
    application_resume_path TEXT,
    -- Offer-related fields
    offer_joining_date TEXT,
    offer_ctc TEXT,
    offer_details TEXT,
    offer_additional_info TEXT,
    offer_rejection_reason TEXT,
    FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE CASCADE,
    FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS tests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id INTEGER NOT NULL,
    test_config_id INTEGER NOT NULL,
    token TEXT UNIQUE NOT NULL,
    expiry_at DATETIME NOT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    status TEXT NOT NULL DEFAULT 'NOT_STARTED',
    score INTEGER,
    proctoring_risk TEXT,
    FOREIGN KEY (application_id) REFERENCES applications(id) ON DELETE CASCADE,
    FOREIGN KEY (test_config_id) REFERENCES test_configs(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS test_questions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    test_id INTEGER NOT NULL,
    question_id INTEGER NOT NULL,
    selected_option TEXT,
    is_correct INTEGER,
    feedback TEXT,
    FOREIGN KEY (test_id) REFERENCES tests(id) ON DELETE CASCADE,
    FOREIGN KEY (question_id) REFERENCES questions(id)
);

CREATE TABLE IF NOT EXISTS test_feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    test_id INTEGER NOT NULL,
    overall_rating INTEGER,
    difficulty_rating INTEGER,
    clarity_rating INTEGER,
    relevance_rating INTEGER,
    comments TEXT,
    suggestions TEXT,
    submitted_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (test_id) REFERENCES tests(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS proctor_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    test_id INTEGER NOT NULL,
    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
    event_type TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS proctor_videos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    test_id INTEGER NOT NULL,
    chunk_index INTEGER NOT NULL,
    encrypted_blob BLOB NOT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    encryption_iv BLOB,
    FOREIGN KEY (test_id) REFERENCES tests(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS ai_reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id INTEGER NOT NULL,
    fit_score INTEGER,
    skills_match TEXT,
    experience_match TEXT,
    education_match TEXT,
    test_performance TEXT,
    summary_text TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (application_id) REFERENCES applications(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS interviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id INTEGER NOT NULL,
    interview_date DATETIME NOT NULL,
    interview_link TEXT,
    token TEXT UNIQUE NOT NULL,
    status TEXT NOT NULL DEFAULT 'SCHEDULED',
    notes TEXT,
    expiry_hours INTEGER DEFAULT 24,
    expiry_at DATETIME,
    num_questions INTEGER DEFAULT 10,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (application_id) REFERENCES applications(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS document_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id INTEGER NOT NULL,
    requested_documents TEXT NOT NULL,
    requested_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    status TEXT DEFAULT 'PENDING',
    FOREIGN KEY (application_id) REFERENCES applications(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS document_uploads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id INTEGER NOT NULL,
    document_name TEXT NOT NULL,
    file_path TEXT NOT NULL,
    file_name TEXT NOT NULL,
    file_size INTEGER,
    uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (application_id) REFERENCES applications(id) ON DELETE CASCADE
);

-- Seed an admin user placeholder (password to be set via app logic).
INSERT OR IGNORE INTO users (id, role, username, email, password_hash, name, status)
VALUES (1, 'ADMIN', 'admin', 'admin@example.com', '', 'Admin', 'ACTIVE');

