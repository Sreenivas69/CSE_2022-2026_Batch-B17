import sqlite3
import config
import db

# Sample questions covering different domains
sample_questions = [
    # General/Programming questions
    {
        "domain": "Programming",
        "question_text": "What is the time complexity of binary search?",
        "option_a": "O(n)",
        "option_b": "O(log n)",
        "option_c": "O(n log n)",
        "option_d": "O(1)",
        "correct_option": "B",
        "difficulty": "Medium"
    },
    {
        "domain": "Programming",
        "question_text": "Which data structure follows LIFO (Last In First Out) principle?",
        "option_a": "Queue",
        "option_b": "Stack",
        "option_c": "Array",
        "option_d": "Linked List",
        "correct_option": "B",
        "difficulty": "Easy"
    },
    {
        "domain": "Programming",
        "question_text": "What does SQL stand for?",
        "option_a": "Structured Query Language",
        "option_b": "Simple Query Language",
        "option_c": "Standard Query Language",
        "option_d": "System Query Language",
        "correct_option": "A",
        "difficulty": "Easy"
    },
    {
        "domain": "Programming",
        "question_text": "Which of the following is NOT a programming paradigm?",
        "option_a": "Object-Oriented",
        "option_b": "Functional",
        "option_c": "Procedural",
        "option_d": "Linear",
        "correct_option": "D",
        "difficulty": "Easy"
    },
    {
        "domain": "Programming",
        "question_text": "What is the purpose of a primary key in a database?",
        "option_a": "To store encrypted data",
        "option_b": "To uniquely identify each row",
        "option_c": "To improve query performance",
        "option_d": "To link tables together",
        "correct_option": "B",
        "difficulty": "Medium"
    },
    # Web Development questions
    {
        "domain": "Web Development",
        "question_text": "What does HTML stand for?",
        "option_a": "HyperText Markup Language",
        "option_b": "High-level Text Markup Language",
        "option_c": "Hyperlink and Text Markup Language",
        "option_d": "Home Tool Markup Language",
        "correct_option": "A",
        "difficulty": "Easy"
    },
    {
        "domain": "Web Development",
        "question_text": "Which HTTP method is used to retrieve data from a server?",
        "option_a": "POST",
        "option_b": "PUT",
        "option_c": "GET",
        "option_d": "DELETE",
        "correct_option": "C",
        "difficulty": "Easy"
    },
    {
        "domain": "Web Development",
        "question_text": "What is the purpose of CSS?",
        "option_a": "To structure web pages",
        "option_b": "To style web pages",
        "option_c": "To add interactivity",
        "option_d": "To store data",
        "correct_option": "B",
        "difficulty": "Easy"
    },
    {
        "domain": "Web Development",
        "question_text": "Which JavaScript framework is developed by Facebook?",
        "option_a": "Angular",
        "option_b": "Vue.js",
        "option_c": "React",
        "option_d": "Ember",
        "correct_option": "C",
        "difficulty": "Medium"
    },
    {
        "domain": "Web Development",
        "question_text": "What is REST API?",
        "option_a": "A database management system",
        "option_b": "An architectural style for web services",
        "option_c": "A programming language",
        "option_d": "A web browser",
        "correct_option": "B",
        "difficulty": "Medium"
    },
    # Python questions
    {
        "domain": "Python",
        "question_text": "Which of the following is used to define a function in Python?",
        "option_a": "function",
        "option_b": "def",
        "option_c": "define",
        "option_d": "func",
        "correct_option": "B",
        "difficulty": "Easy"
    },
    {
        "domain": "Python",
        "question_text": "What is the output of: print(type([]))?",
        "option_a": "<class 'tuple'>",
        "option_b": "<class 'list'>",
        "option_c": "<class 'array'>",
        "option_d": "<class 'dict'>",
        "correct_option": "B",
        "difficulty": "Easy"
    },
    {
        "domain": "Python",
        "question_text": "Which method is used to add an element to a list in Python?",
        "option_a": "add()",
        "option_b": "append()",
        "option_c": "insert()",
        "option_d": "push()",
        "correct_option": "B",
        "difficulty": "Easy"
    },
    {
        "domain": "Python",
        "question_text": "What is a Python decorator?",
        "option_a": "A design pattern",
        "option_b": "A function that modifies another function",
        "option_c": "A data type",
        "option_d": "A loop construct",
        "correct_option": "B",
        "difficulty": "Medium"
    },
    {
        "domain": "Python",
        "question_text": "Which of the following is NOT a Python data structure?",
        "option_a": "List",
        "option_b": "Dictionary",
        "option_c": "Array",
        "option_d": "Tuple",
        "correct_option": "C",
        "difficulty": "Easy"
    },
    # General Knowledge/Problem Solving
    {
        "domain": "General",
        "question_text": "What is the full form of API?",
        "option_a": "Application Programming Interface",
        "option_b": "Application Process Integration",
        "option_c": "Automated Programming Interface",
        "option_d": "Advanced Programming Interface",
        "correct_option": "A",
        "difficulty": "Easy"
    },
    {
        "domain": "General",
        "question_text": "What is version control?",
        "option_a": "A method to track changes in code",
        "option_b": "A database system",
        "option_c": "A programming language",
        "option_d": "A web framework",
        "correct_option": "A",
        "difficulty": "Medium"
    },
    {
        "domain": "General",
        "question_text": "Which of the following is a NoSQL database?",
        "option_a": "MySQL",
        "option_b": "PostgreSQL",
        "option_c": "MongoDB",
        "option_d": "SQLite",
        "correct_option": "C",
        "difficulty": "Medium"
    },
    {
        "domain": "General",
        "question_text": "What is the purpose of unit testing?",
        "option_a": "To test the entire application",
        "option_b": "To test individual components",
        "option_c": "To test user interface",
        "option_d": "To test database connections",
        "correct_option": "B",
        "difficulty": "Medium"
    },
    {
        "domain": "General",
        "question_text": "What is the difference between HTTP and HTTPS?",
        "option_a": "HTTPS is faster",
        "option_b": "HTTPS is encrypted",
        "option_c": "HTTP is more secure",
        "option_d": "No difference",
        "correct_option": "B",
        "difficulty": "Easy"
    }
]

def seed_questions():
    conn = sqlite3.connect(config.DATABASE_PATH)
    cur = conn.cursor()
    
    # Check if questions already exist
    cur.execute('SELECT COUNT(*) FROM questions')
    existing_count = cur.fetchone()[0]
    
    if existing_count > 0:
        print(f'Database already has {existing_count} questions.')
        response = input('Do you want to add more questions? (y/n): ')
        if response.lower() != 'y':
            print('Skipping seed.')
            conn.close()
            return
    
    # Insert questions
    inserted = 0
    for q in sample_questions:
        try:
            cur.execute(
                """INSERT INTO questions (domain, question_text, option_a, option_b, option_c, option_d, correct_option, difficulty)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (q['domain'], q['question_text'], q['option_a'], q['option_b'], 
                 q['option_c'], q['option_d'], q['correct_option'], q['difficulty'])
            )
            inserted += 1
        except sqlite3.IntegrityError:
            # Skip if duplicate
            pass
    
    conn.commit()
    print(f'Successfully inserted {inserted} questions.')
    conn.close()

def _seed_questions_if_needed():
    """Seed sample questions if the questions table is empty"""
    try:
        # Check if questions exist
        count_row = db.query_one("SELECT COUNT(*) as count FROM questions")
        count = dict(count_row).get("count", 0) if count_row else 0
        
        if count == 0:
            # Insert questions
            for q in sample_questions:
                try:
                    db.execute(
                        """INSERT INTO questions (domain, question_text, option_a, option_b, option_c, option_d, correct_option, difficulty)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                        (q['domain'], q['question_text'], q['option_a'], q['option_b'], 
                         q['option_c'], q['option_d'], q['correct_option'], q['difficulty'])
                    )
                except Exception:
                    # Skip if duplicate or error
                    pass
            
            print("Seeded 20 sample questions into the database.")
    except Exception as e:
        # If questions table doesn't exist yet or other error, that's okay
        # It will be created on next init-db
        pass


if __name__ == "__main__":
    seed_questions()



