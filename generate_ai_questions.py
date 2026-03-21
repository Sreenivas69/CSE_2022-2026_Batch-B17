import sys
import os
import json

# Add project root to path
sys.path.insert(0, os.path.dirname(__file__))

from services import ai_client
import config
import db

# Domain configurations with job descriptions and required skills
DOMAIN_CONFIGS = {
    "Python": {
        "job_description": "Python Developer position requiring expertise in Python programming, web frameworks, and software development",
        "required_skills": "Python, Flask, Django, REST APIs, SQL, OOP, Data Structures, Algorithms"
    },
    "JavaScript": {
        "job_description": "JavaScript Developer position requiring expertise in frontend and backend JavaScript development",
        "required_skills": "JavaScript, Node.js, React, Vue.js, Express, TypeScript, HTML, CSS"
    },
    "Java": {
        "job_description": "Java Developer position requiring expertise in Java programming and enterprise applications",
        "required_skills": "Java, Spring Framework, Hibernate, Maven, REST APIs, Microservices, JUnit"
    },
    "Data Science": {
        "job_description": "Data Scientist position requiring expertise in data analysis, machine learning, and statistical modeling",
        "required_skills": "Python, Pandas, NumPy, Scikit-learn, TensorFlow, SQL, Statistics, Machine Learning"
    },
    "DevOps": {
        "job_description": "DevOps Engineer position requiring expertise in CI/CD, cloud infrastructure, and automation",
        "required_skills": "Docker, Kubernetes, AWS, Jenkins, Git, Linux, Terraform, Ansible"
    },
    "Frontend": {
        "job_description": "Frontend Developer position requiring expertise in building user interfaces and web applications",
        "required_skills": "HTML, CSS, JavaScript, React, Vue.js, Angular, Responsive Design, Web Performance"
    },
    "Backend": {
        "job_description": "Backend Developer position requiring expertise in server-side development and APIs",
        "required_skills": "Node.js, Python, REST APIs, GraphQL, Databases, Microservices, API Design"
    },
    "Full Stack": {
        "job_description": "Full Stack Developer position requiring expertise in both frontend and backend development",
        "required_skills": "JavaScript, Python, React, Node.js, SQL, REST APIs, HTML, CSS, Git"
    },
    "Machine Learning": {
        "job_description": "Machine Learning Engineer position requiring expertise in ML models and algorithms",
        "required_skills": "Python, TensorFlow, PyTorch, Scikit-learn, Deep Learning, Neural Networks, Data Preprocessing"
    },
    "Cloud": {
        "job_description": "Cloud Engineer position requiring expertise in cloud platforms and infrastructure",
        "required_skills": "AWS, Azure, GCP, Docker, Kubernetes, Terraform, Cloud Architecture, CI/CD"
    }
}


def generate_questions_for_domain(domain, num_questions=20):
    """Generate questions for a specific domain using AI"""
    print(f"\n{'='*70}")
    print(f"Generating {num_questions} questions for domain: {domain}")
    print(f"{'='*70}")
    
    if domain not in DOMAIN_CONFIGS:
        print(f"Error: Domain '{domain}' not found in configurations")
        return None
    
    config_data = DOMAIN_CONFIGS[domain]
    job_description = config_data["job_description"]
    required_skills = config_data["required_skills"]
    
    print(f"Job Description: {job_description[:100]}...")
    print(f"Required Skills: {required_skills}")
    print(f"AI Provider: {config.AI_PROVIDER}")
    if config.AI_PROVIDER == "openai":
        print(f"OpenAI Model: {config.OPENAI_MODEL}")
        print(f"OpenAI API Key: {'Set' if config.OPENAI_API_KEY else 'Not Set'}")
    else:
        print(f"Hugging Face Model: {config.HF_MODEL}")
        print(f"HF Token: {'Set' if config.HF_TOKEN else 'Not Set'}")
    print()
    
    try:
        questions = ai_client.generate_mcq_questions(
            job_description=job_description,
            required_skills=required_skills,
            num_questions=num_questions,
            used_question_ids=set(),  # Empty set - no exclusions
            allow_stub_fallback=False  # Don't use stub questions - only AI
        )
        
        if questions and len(questions) > 0:
            print(f"✅ Successfully generated {len(questions)} questions using AI")
            return questions
        else:
            print(f"❌ No questions generated")
            return None
            
    except Exception as e:
        print(f"❌ Error generating questions: {e}")
        import traceback
        traceback.print_exc()
        return None


def save_questions_to_database(questions, domain):
    """Save generated questions to the database"""
    if not questions:
        print("No questions to save")
        return
    
    print(f"\nSaving {len(questions)} questions to database...")
    saved_count = 0
    skipped_count = 0
    
    for q in questions:
        try:
            # Check if question already exists
            existing = db.query_one(
                "SELECT id FROM questions WHERE question_text = ? LIMIT 1",
                (q.get("question_text", ""),)
            )
            
            if existing:
                skipped_count += 1
                continue
            
            # Insert new question
            question_id = db.execute(
                """INSERT INTO questions (domain, question_text, option_a, option_b, option_c, option_d, correct_option, difficulty)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    domain,
                    q.get("question_text", ""),
                    q.get("option_a", ""),
                    q.get("option_b", ""),
                    q.get("option_c", ""),
                    q.get("option_d", ""),
                    q.get("correct_option", "A"),
                    q.get("difficulty", "Medium")
                )
            )
            saved_count += 1
            print(f"  ✓ Saved question {saved_count}: {q.get('question_text', '')[:60]}...")
            
        except Exception as e:
            print(f"  ✗ Error saving question: {e}")
    
    print(f"\n✅ Saved {saved_count} new questions")
    if skipped_count > 0:
        print(f"⚠️  Skipped {skipped_count} duplicate questions")


def save_questions_to_file(questions, domain, filename=None):
    """Save generated questions to a JSON file"""
    if not questions:
        return
    
    if filename is None:
        filename = f"questions_{domain.lower().replace(' ', '_')}.json"
    
    output = {
        "domain": domain,
        "total_questions": len(questions),
        "questions": questions
    }
    
    with open(filename, 'w', encoding='utf-8') as f:
        json.dump(output, f, indent=2, ensure_ascii=False)
    
    print(f"\n✅ Saved {len(questions)} questions to {filename}")


def main():
    """Main function to generate questions"""
    print("="*70)
    print("AI Question Generator for Multiple Domains")
    print("="*70)
    print(f"AI Provider: {config.AI_PROVIDER}")
    
    # Check OpenAI configuration first (preferred)
    if not config.OPENAI_API_KEY:
        print("\n" + "="*70)
        print("⚠️  OPENAI_API_KEY not configured!")
        print("="*70)
        print("Hugging Face models are returning 404 errors and may not work.")
        print("\nTo use GPT models (recommended):")
        print("1. Get API key from: https://platform.openai.com/api-keys")
        print("2. Edit config.py and set: OPENAI_API_KEY = 'sk-your-key-here'")
        print("   OR set environment: export OPENAI_API_KEY='sk-your-key-here'")
        print("\nThe system will try Hugging Face, but it may fail with 404 errors.")
        response = input("\nContinue with Hugging Face anyway? (y/n): ")
        if response.lower() != 'y':
            print("\nPlease set OPENAI_API_KEY in config.py and try again.")
            return
    else:
        print(f"OpenAI API Key: Set")
        print(f"OpenAI Model: {config.OPENAI_MODEL}")
    
    if config.AI_PROVIDER == "huggingface":
        print(f"Hugging Face Model: {config.HF_MODEL}")
        print(f"HF Token: {'✅ Set' if config.HF_TOKEN else '❌ Not Set'}")
    
    print()
    
    print("\nAvailable domains:")
    for i, domain in enumerate(DOMAIN_CONFIGS.keys(), 1):
        print(f"  {i}. {domain}")
    
    print("\nOptions:")
    print("  1. Generate for all domains")
    print("  2. Generate for specific domain(s)")
    print("  3. Generate for single domain")
    
    choice = input("\nEnter choice (1/2/3): ").strip()
    
    if choice == "1":
        # Generate for all domains
        num_questions = int(input("Number of questions per domain (default 20): ") or "20")
        domains = list(DOMAIN_CONFIGS.keys())
    elif choice == "2":
        # Generate for specific domains
        domain_list = input("Enter domain names (comma-separated): ").strip()
        # Parse domain names - support both numbers and names
        domain_inputs = [d.strip() for d in domain_list.split(",")]
        domains = []
        domain_list_items = list(DOMAIN_CONFIGS.keys())
        for inp in domain_inputs:
            # Check if it's a number
            try:
                domain_num = int(inp)
                if 1 <= domain_num <= len(domain_list_items):
                    domains.append(domain_list_items[domain_num - 1])
                else:
                    print(f"  ⚠️  Invalid domain number: {domain_num}")
            except ValueError:
                # It's a domain name
                if inp in DOMAIN_CONFIGS:
                    domains.append(inp)
                else:
                    print(f"  ⚠️  Unknown domain: {inp}")
        num_questions = int(input("Number of questions per domain (default 20): ") or "20")
    elif choice == "3":
        # Generate for single domain
        domain = input("Enter domain name: ").strip()
        domains = [domain]
        num_questions = int(input("Number of questions (default 20): ") or "20")
    else:
        print("Invalid choice")
        return
    
    # Ask for output format
    print("\nOutput options:")
    print("  1. Save to database only")
    print("  2. Save to JSON file only")
    print("  3. Save to both database and JSON file")
    output_choice = input("Enter choice (1/2/3, default 3): ").strip() or "3"
    
    # Generate questions for each domain
    all_questions = {}
    for domain in domains:
        if domain not in DOMAIN_CONFIGS:
            print(f"\n⚠️  Skipping unknown domain: {domain}")
            continue
        
        questions = generate_questions_for_domain(domain, num_questions)
        
        if questions:
            all_questions[domain] = questions
            
            # Save based on user choice
            if output_choice in ["1", "3"]:
                save_questions_to_database(questions, domain)
            
            if output_choice in ["2", "3"]:
                save_questions_to_file(questions, domain)
        else:
            print(f"\n⚠️  Failed to generate questions for {domain}")
    
    # Summary
    print("\n" + "="*70)
    print("Generation Summary")
    print("="*70)
    for domain, questions in all_questions.items():
        print(f"  {domain}: {len(questions)} questions")
    print("="*70)


if __name__ == "__main__":
    main()

