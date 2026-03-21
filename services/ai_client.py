import json
import requests
import random
import config

# Try to use OpenAI library if available
try:
    import openai
    OPENAI_AVAILABLE = True
except ImportError:
    OPENAI_AVAILABLE = False

# Try to use Hugging Face client library if available
try:
    from huggingface_hub import InferenceClient
    HF_CLIENT_AVAILABLE = True
except ImportError:
    HF_CLIENT_AVAILABLE = False


def _hf_headers():
    if not config.HF_TOKEN:
        return None
    return {"Authorization": f"Bearer {config.HF_TOKEN}"}


def generate_mcq_variant(question_text):
    # Stub: return simple paraphrase if no HF token.
    if not _hf_headers():
        return f"{question_text} (variant)"
    payload = {"inputs": question_text}
    try:
        resp = requests.post(
            f"https://router.huggingface.co/models/{config.HF_MODEL}",
            headers=_hf_headers(),
            json=payload,
            timeout=10,
        )
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, list) and data and isinstance(data[0], dict) and "generated_text" in data[0]:
                return data[0]["generated_text"]
        return f"{question_text} (variant)"
    except Exception:
        return f"{question_text} (variant)"


def compute_fit_score(skills_text, job_desc, test_score=None):
    """
    Calculate fit score based on employee skills and job requirements.
    test_score is optional - if provided, it influences the score.
    """
    # Simple deterministic stub when HF token absent.
    if not _hf_headers():
        base = 50
        # Calculate base score from skills match
        if skills_text and job_desc:
            skills_lower = skills_text.lower()
            job_lower = job_desc.lower()
            # Simple keyword matching
            required_skills = job_lower.split()
            matched = sum(1 for skill in required_skills if skill in skills_lower)
            if len(required_skills) > 0:
                match_ratio = matched / len(required_skills)
                base = int(30 + (match_ratio * 40))  # 30-70 range
        
        if test_score:
            bonus = min(test_score or 0, 30)
            base = min(100, base + bonus)
        
        summary = f"Profile-based fit score calculated from skills match."
        if test_score:
            summary += f" Test performance: {test_score}%"
        return base, summary
    
    prompt = (
        "Candidate skills: "
        + (skills_text or "Not specified")
        + "\nJob description: "
        + (job_desc or "Not specified")
    )
    if test_score:
        prompt += "\nTest score: " + str(test_score)
    prompt += "\nReturn a fit score 0-100 and a short summary as JSON with keys fit_score and summary."
    
    try:
        resp = requests.post(
            f"https://router.huggingface.co/models/{config.HF_MODEL}",
            headers=_hf_headers(),
            json={"inputs": prompt},
            timeout=12,
        )
        if resp.status_code == 200:
            text = resp.text
            try:
                data = json.loads(text)
                fit_score = int(data.get("fit_score", 60))
                summary = data.get("summary", "Generated summary.")
                return fit_score, summary
            except Exception:
                pass
        return 60, "AI generated summary placeholder."
    except Exception:
        return 60, "AI service unavailable; using fallback."


def calculate_initial_risk_level(skills_text, job_requirements, experience, job_experience_level):
    """
    Calculate initial risk level based on profile-job match.
    Higher mismatch = higher risk (potential for cheating or misrepresentation).
    Returns: 'LOW', 'MEDIUM', or 'HIGH'
    """
    risk_score = 0
    
    # Check skills match
    if skills_text and job_requirements:
        skills_lower = (skills_text or "").lower()
        req_lower = (job_requirements or "").lower()
        required_keywords = [w for w in req_lower.split() if len(w) > 3]  # Filter short words
        matched = sum(1 for kw in required_keywords if kw in skills_lower)
        if len(required_keywords) > 0:
            match_ratio = matched / len(required_keywords)
            if match_ratio < 0.3:
                risk_score += 3  # High mismatch
            elif match_ratio < 0.6:
                risk_score += 1  # Medium mismatch
    else:
        risk_score += 2  # Missing information
    
    # Check experience match
    if job_experience_level and experience:
        exp_lower = (experience or "").lower()
        job_exp_lower = (job_experience_level or "").lower()
        # Simple heuristic: if job requires "senior" but profile says "junior" or "fresher"
        if "senior" in job_exp_lower or "experienced" in job_exp_lower:
            if "fresher" in exp_lower or "junior" in exp_lower or "entry" in exp_lower:
                risk_score += 2
        elif "fresher" in job_exp_lower or "entry" in job_exp_lower:
            if "senior" in exp_lower or "lead" in exp_lower:
                risk_score += 1  # Overqualified might be less risky
    elif job_experience_level and not experience:
        risk_score += 1  # Missing experience info
    
    # Determine risk level
    if risk_score >= 4:
        return "HIGH"
    elif risk_score >= 2:
        return "MEDIUM"
    else:
        return "LOW"


def generate_mcq_questions(job_description, required_skills, num_questions=10, used_question_ids=None, allow_stub_fallback=True):
    """
    Generate MCQ questions based on job description and required skills using AI.
    Returns a list of question dictionaries with: question_text, option_a, option_b, option_c, option_d, correct_option, difficulty, domain
    
    Args:
        job_description: Job description text
        required_skills: Required skills text
        num_questions: Number of questions to generate
        used_question_ids: Set of question IDs to exclude
        allow_stub_fallback: If False, raise error instead of using stub questions
    """
    if used_question_ids is None:
        used_question_ids = set()
    
    # Check which AI provider to use
    # Always check if OpenAI is available (try importing)
    openai_available = False
    try:
        # Try importing openai - if it works, it's available
        import openai
        # Verify it's actually the openai module by checking for a key attribute
        if hasattr(openai, 'OpenAI'):
            openai_available = True
        else:
            openai_available = False
    except (ImportError, AttributeError):
        openai_available = False
    
    use_openai = (config.AI_PROVIDER == "openai" and config.OPENAI_API_KEY and openai_available)
    use_huggingface = (config.AI_PROVIDER == "huggingface" and _hf_headers())
    
    # Debug output to help diagnose issues
    if config.AI_PROVIDER == "openai":
        print(f"[AI] Provider check:")
        print(f"  - AI_PROVIDER: {config.AI_PROVIDER}")
        print(f"  - OPENAI_API_KEY: {'Set' if config.OPENAI_API_KEY else 'Not Set'}")
        print(f"  - openai_available: {openai_available}")
        print(f"  - use_openai: {use_openai}")
        if not use_openai:
            print(f"  - Reason: AI_PROVIDER='{config.AI_PROVIDER}', API_KEY={'Set' if config.OPENAI_API_KEY else 'Not Set'}, openai_available={openai_available}")
    
    # If no AI provider available, use stub questions (unless fallback is disabled)
    if not use_openai and not use_huggingface:
        if allow_stub_fallback:
            print("[AI] No AI provider configured (OpenAI or Hugging Face), using stub questions")
            return _generate_stub_questions(job_description, required_skills, num_questions, used_question_ids)
        else:
            raise Exception("No AI provider configured. Set OPENAI_API_KEY in config.py or environment variable")
    
    # Create prompt for question generation
    prompt = f"""Generate {num_questions} multiple choice questions for a technical assessment.

Job Description: {job_description or 'General technical role'}
Required Skills: {required_skills or 'General programming'}

Generate questions that are relevant to the job description and required skills. 
70% of questions should be domain-specific (related to the skills), and 30% should be general aptitude/reasoning questions.

Return the questions as a JSON array with this exact format:
[
  {{
    "question_text": "What is Python?",
    "option_a": "A programming language",
    "option_b": "A database",
    "option_c": "A framework",
    "option_d": "An operating system",
    "correct_option": "A",
    "difficulty": "Easy",
    "domain": "Python"
  }}
]

Important:
- Return ONLY valid JSON, no markdown code blocks or extra text
- Each question must have all 4 options (option_a, option_b, option_c, option_d)
- correct_option must be "A", "B", "C", or "D"
- difficulty should be "Easy", "Medium", or "Hard"
- domain should match the required skills or be "General" for aptitude questions

Generate exactly {num_questions} questions:"""
    
    # Use Hugging Face only (as per user preference)
    if use_huggingface:
        return _generate_with_huggingface(prompt, num_questions, allow_stub_fallback, job_description, required_skills, used_question_ids)
    
    # Try OpenAI only if Hugging Face is not available (should not happen if config is set correctly)
    if use_openai:
        try:
            return _generate_with_openai(prompt, num_questions, allow_stub_fallback, job_description, required_skills, used_question_ids)
        except Exception as e:
            print(f"[AI] OpenAI generation failed: {e}")
            if not allow_stub_fallback:
                raise
            # Fall through to stub questions if OpenAI fails
    
    # Should not reach here, but just in case
    if allow_stub_fallback:
        return _generate_stub_questions(job_description, required_skills, num_questions, used_question_ids)
    else:
        raise Exception("AI generation failed and stub fallback is disabled")


def _generate_with_openai(prompt, num_questions, allow_stub_fallback, job_description, required_skills, used_question_ids):
    """Generate questions using OpenAI GPT models"""
    print(f"[AI] Using OpenAI model: {config.OPENAI_MODEL}")
    
    try:
        # Use OpenAI client (v1.0+ format)
        client = openai.OpenAI(api_key=config.OPENAI_API_KEY)
        response = client.chat.completions.create(
            model=config.OPENAI_MODEL,
            messages=[
                {"role": "system", "content": "You are an expert at creating technical assessment questions. Always return valid JSON arrays with no markdown code blocks or extra text."},
                {"role": "user", "content": prompt}
            ],
            temperature=0.7,
            max_tokens=4000
        )
        response_text = response.choices[0].message.content.strip()
        print(f"[AI] Received response from OpenAI (first 500 chars): {response_text[:500]}")
        
        # Parse JSON from response
        import re
        # Remove markdown code blocks if present
        response_text = re.sub(r'```json\s*', '', response_text)
        response_text = re.sub(r'```\s*', '', response_text)
        
        # Try to extract JSON array
        json_match = re.search(r'\[[\s\S]*\]', response_text)
        if json_match:
            data = json.loads(json_match.group())
        else:
            data = json.loads(response_text)
        
        # Process questions
        if isinstance(data, list) and len(data) > 0:
            questions = []
            for q in data[:num_questions]:
                if isinstance(q, dict) and "question_text" in q:
                    questions.append({
                        "question_text": q.get("question_text", "").strip(),
                        "option_a": q.get("option_a", "").strip(),
                        "option_b": q.get("option_b", "").strip(),
                        "option_c": q.get("option_c", "").strip(),
                        "option_d": q.get("option_d", "").strip(),
                        "correct_option": q.get("correct_option", "A").strip().upper(),
                        "difficulty": q.get("difficulty", "Medium").strip(),
                        "domain": q.get("domain", "General").strip()
                    })
            
            if len(questions) > 0:
                print(f"[AI] Successfully generated {len(questions)} questions using OpenAI")
                return questions
        
        raise Exception("No valid questions found in OpenAI response")
        
    except openai.RateLimitError as e:
        error_msg = "OpenAI quota exceeded. Please add billing/credits at https://platform.openai.com/account/billing"
        print(f"[AI] OpenAI quota error: {error_msg}")
        if allow_stub_fallback:
            print("[AI] Falling back to stub questions")
            return _generate_stub_questions(job_description, required_skills, num_questions, used_question_ids)
        else:
            raise Exception(error_msg)
    except openai.AuthenticationError as e:
        error_msg = "OpenAI authentication failed. Please check your API key in config.py"
        print(f"[AI] OpenAI auth error: {error_msg}")
        if allow_stub_fallback:
            print("[AI] Falling back to stub questions")
            return _generate_stub_questions(job_description, required_skills, num_questions, used_question_ids)
        else:
            raise Exception(error_msg)
    except Exception as e:
        error_msg = f"OpenAI question generation failed: {e}"
        print(f"[AI] OpenAI error: {error_msg}")
        if allow_stub_fallback:
            print("[AI] Falling back to stub questions")
            return _generate_stub_questions(job_description, required_skills, num_questions, used_question_ids)
        else:
            raise Exception(error_msg)


def _generate_with_huggingface(prompt, num_questions, allow_stub_fallback, job_description, required_skills, used_question_ids):
    """Generate questions using Hugging Face models"""
    print(f"[AI] Attempting to generate {num_questions} questions using model: {config.HF_MODEL}")
    print(f"[AI] HF_TOKEN present: {bool(config.HF_TOKEN)}")
    
    try:
        # Try using Hugging Face InferenceClient first (handles routing automatically)
        if HF_CLIENT_AVAILABLE and config.HF_TOKEN:
            try:
                print(f"[AI] Using Hugging Face InferenceClient")
                client = InferenceClient(model=config.HF_MODEL, token=config.HF_TOKEN)
                
                # Generate text with the prompt
                response_text = client.text_generation(
                    prompt,
                    max_new_tokens=2000,
                    temperature=0.7,
                    return_full_text=False
                )
                
                print(f"[AI] Received response from InferenceClient (first 500 chars): {response_text[:500]}")
                
                # Try to parse JSON from response
                import re
                json_match = re.search(r'\[[\s\S]*\]', response_text)
                if json_match:
                    try:
                        data = json.loads(json_match.group())
                        # Process the data (same as below)
                        if isinstance(data, list) and len(data) > 0:
                            questions = []
                            for q in data[:num_questions]:
                                if isinstance(q, dict) and "question_text" in q:
                                    questions.append({
                                        "question_text": q.get("question_text", "").strip(),
                                        "option_a": q.get("option_a", "").strip(),
                                        "option_b": q.get("option_b", "").strip(),
                                        "option_c": q.get("option_c", "").strip(),
                                        "option_d": q.get("option_d", "").strip(),
                                        "correct_option": q.get("correct_option", "A").strip().upper(),
                                        "difficulty": q.get("difficulty", "Medium").strip(),
                                        "domain": q.get("domain", "General").strip()
                                    })
                            
                            if len(questions) > 0:
                                print(f"[AI] Successfully generated {len(questions)} questions using InferenceClient")
                                return questions
                    except Exception as e:
                        print(f"[AI] Error parsing InferenceClient response: {e}")
            except Exception as e:
                error_str = str(e)
                if "410" in error_str or "deprecated" in error_str.lower():
                    print(f"[AI] InferenceClient using deprecated endpoint, falling back to direct API")
                else:
                    print(f"[AI] InferenceClient failed: {e}, falling back to direct API calls")
        
        # Fallback to direct API calls with router endpoint
        # Try AI generation with retry logic
        max_retries = 2
        resp = None
        for attempt in range(max_retries):
            try:
                # Use parameters optimized for instruction-tuned models
                # Some models work better with parameters, others don't - try both
                try:
                    payload = {
                        "inputs": prompt,
                        "parameters": {
                            "max_new_tokens": 2000,
                            "temperature": 0.7,
                            "return_full_text": False
                        }
                    }
                    # Use router endpoint (api-inference is deprecated and returns 410)
                    resp = requests.post(
                        f"https://router.huggingface.co/models/{config.HF_MODEL}",
                        headers=_hf_headers(),
                        json=payload,
                        timeout=90,
                    )
                except Exception:
                    # Fallback to simple payload if parameters cause issues
                    resp = requests.post(
                        f"https://router.huggingface.co/models/{config.HF_MODEL}",
                        headers=_hf_headers(),
                        json={"inputs": prompt},
                        timeout=90,
                    )
                
                print(f"[AI] Response status: {resp.status_code} (attempt {attempt + 1}/{max_retries})")
                
                if resp.status_code == 200:
                    break
                elif resp.status_code == 503 and attempt < max_retries - 1:
                    # Model is loading, wait and retry
                    import time
                    wait_time = 10 * (attempt + 1)  # 10s, 20s
                    print(f"[AI] Model loading, waiting {wait_time}s before retry...")
                    time.sleep(wait_time)
                    continue
                else:
                    print(f"[AI] API error: {resp.status_code} - {resp.text[:200]}")
                    if attempt < max_retries - 1:
                        import time
                        time.sleep(5)  # Wait before retry
                        continue
                    break
            except requests.exceptions.Timeout:
                if attempt < max_retries - 1:
                    print(f"[AI] Timeout on attempt {attempt + 1}, retrying...")
                    import time
                    time.sleep(5)
                    continue
                else:
                    raise
        
        if resp and resp.status_code == 200:
            text = resp.text
            print(f"[AI] Response text (first 500 chars): {text[:500]}")
            
            # Try to parse JSON response
            try:
                import re
                data = None
                
                # Handle different response formats
                if isinstance(text, str):
                    # Try to extract JSON array from text
                    json_match = re.search(r'\[[\s\S]*\]', text)
                    if json_match:
                        try:
                            data = json.loads(json_match.group())
                        except:
                            pass
                    
                    # If that didn't work, try parsing entire response
                    if data is None:
                        try:
                            data = json.loads(text)
                        except:
                            pass
                else:
                    data = text
                
                # Handle list of lists or dicts with generated_text
                if isinstance(data, list) and len(data) > 0:
                    if isinstance(data[0], list):
                        data = data[0]
                    elif isinstance(data[0], dict):
                        # Check for generated_text field
                        if "generated_text" in data[0]:
                            gen_text = data[0]["generated_text"]
                            # Try to extract JSON from generated_text
                            json_match = re.search(r'\[[\s\S]*\]', gen_text)
                            if json_match:
                                try:
                                    data = json.loads(json_match.group())
                                except:
                                    # Try cleaning the JSON string
                                    json_str = json_match.group()
                                    # Remove any markdown code blocks
                                    json_str = re.sub(r'```json\s*', '', json_str)
                                    json_str = re.sub(r'```\s*', '', json_str)
                                    try:
                                        data = json.loads(json_str)
                                    except:
                                        print(f"[AI] Could not parse JSON from generated_text: {gen_text[:300]}")
                                        raise ValueError("No valid JSON found in generated_text")
                            else:
                                # No JSON array found, try to parse the entire generated_text
                                try:
                                    # Remove markdown code blocks if present
                                    cleaned = re.sub(r'```json\s*', '', gen_text)
                                    cleaned = re.sub(r'```\s*', '', cleaned)
                                    data = json.loads(cleaned)
                                except:
                                    print(f"[AI] Could not extract JSON from generated_text: {gen_text[:300]}")
                                    raise ValueError("No valid JSON found in generated_text")
                        # Some models return the data directly in the dict
                        elif "question_text" in data[0]:
                            # Already in the right format
                            pass
                
                # Validate and return questions
                if isinstance(data, list) and len(data) > 0:
                    questions = []
                    for q in data[:num_questions]:
                        if isinstance(q, dict) and "question_text" in q:
                            questions.append({
                                "question_text": q.get("question_text", "").strip(),
                                "option_a": q.get("option_a", "").strip(),
                                "option_b": q.get("option_b", "").strip(),
                                "option_c": q.get("option_c", "").strip(),
                                "option_d": q.get("option_d", "").strip(),
                                "correct_option": q.get("correct_option", "A").strip().upper(),
                                "difficulty": q.get("difficulty", "Medium").strip(),
                                "domain": q.get("domain", "General").strip()
                            })
                    
                    if len(questions) > 0:
                        print(f"[AI] Successfully generated {len(questions)} questions from AI")
                        return questions
                    else:
                        print(f"[AI] No valid questions found in parsed data")
                else:
                    print(f"[AI] Response is not a valid list. Type: {type(data)}, Value: {str(data)[:200]}")
                    
            except Exception as e:
                print(f"[AI] Error parsing AI response: {e}")
                import traceback
                traceback.print_exc()
        elif resp.status_code == 503:
            if allow_stub_fallback:
                print(f"[AI] Model is loading (503). This may take a minute. Falling back to stub questions.")
            else:
                print(f"[AI] Model is loading (503). This may take a minute.")
                raise Exception("AI model is loading (503). Please wait a few minutes and try again, or check if the model is available.")
        else:
            print(f"[AI] API returned status {resp.status_code}: {resp.text[:500]}")
        
        # Fallback to stub if AI fails (only if allowed)
        if allow_stub_fallback:
            print(f"[AI] Falling back to stub questions")
            return _generate_stub_questions(job_description, required_skills, num_questions, used_question_ids)
        else:
            # Raise error if stub fallback is disabled
            error_msg = f"AI question generation failed. Status: {resp.status_code if resp else 'No response'}"
            if resp:
                error_msg += f". Response: {resp.text[:200]}"
            error_msg += ". Please check your HF_TOKEN and model availability."
            raise Exception(error_msg)
    except requests.exceptions.Timeout:
        if allow_stub_fallback:
            print(f"[AI] Request timeout. Falling back to stub questions.")
            return _generate_stub_questions(job_description, required_skills, num_questions, used_question_ids)
        else:
            raise Exception(f"AI question generation timed out. Please check your connection and try again.")
    except Exception as e:
        if allow_stub_fallback:
            print(f"[AI] Error calling AI service: {e}")
            import traceback
            traceback.print_exc()
            return _generate_stub_questions(job_description, required_skills, num_questions, used_question_ids)
        else:
            raise Exception(f"AI question generation failed: {e}")


def _generate_stub_questions(job_description, required_skills, num_questions, used_question_ids=None):
    """Generate deterministic stub questions when AI is not available"""
    if used_question_ids is None:
        used_question_ids = set()
    # Extract domain from required_skills or job_description
    domain = "General"
    text = (required_skills or "") + " " + (job_description or "")
    text_lower = text.lower()
    
    if any(word in text_lower for word in ["python", "django", "flask"]):
        domain = "Python"
    elif any(word in text_lower for word in ["javascript", "react", "node", "web", "html", "css"]):
        domain = "Web Development"
    elif any(word in text_lower for word in ["sql", "database", "mysql", "postgresql"]):
        domain = "Database"
    elif any(word in text_lower for word in ["java", "spring"]):
        domain = "Java"
    elif any(word in text_lower for word in ["programming", "code", "algorithm"]):
        domain = "Programming"
    
    # Generate unique questions based on domain
    questions = []
    
    # Question templates for different domains
    question_templates = {
        "Python": [
            ("What is the output of: print(2 ** 3)?", ["6", "8", "9", "5"], "B", "Easy"),
            ("Which keyword is used to define a function in Python?", ["func", "def", "function", "define"], "B", "Easy"),
            ("What does 'self' represent in a Python class?", ["The class itself", "The instance of the class", "A keyword", "Nothing"], "B", "Medium"),
            ("Which data structure in Python is mutable?", ["Tuple", "String", "List", "Frozenset"], "C", "Easy"),
            ("What is the time complexity of list.append() in Python?", ["O(1)", "O(n)", "O(log n)", "O(n²)"], "A", "Medium"),
            ("Which module is used for regular expressions in Python?", ["regex", "re", "regexp", "pattern"], "B", "Easy"),
            ("What is a decorator in Python?", ["A function that modifies another function", "A variable", "A class", "A module"], "A", "Hard"),
            ("Which method is used to remove an item from a list by value?", ["remove()", "delete()", "pop()", "discard()"], "A", "Easy"),
            ("What is the difference between '==' and 'is' in Python?", ["No difference", "'==' compares values, 'is' compares identity", "'is' compares values, '==' compares identity", "Both are same"], "B", "Medium"),
            ("Which exception is raised when a key is not found in a dictionary?", ["KeyError", "IndexError", "ValueError", "AttributeError"], "A", "Easy"),
            
            ("Which of the following is used to define a function in Python?", ["function", "def", "define", "func"], "B", "Easy"),
            ("What is the output of: print(type([]))?", ["<class 'tuple'>", "<class 'list'>", "<class 'array'>", "<class 'dict'>"], "B", "Easy"),
            ("Which method is used to add an element to a list in Python?", ["add()", "append()", "insert()", "push()"], "B", "Easy"),
            ("What is a Python decorator?", ["A design pattern", "A function that modifies another function", "A data type", "A loop construct"], "B", "Medium"),
            ("Which of the following is NOT a Python data structure?", ["List", "Dictionary", "Array", "Tuple"], "C", "Easy"),
        ],
        "Web Development": [
            ("What does HTML stand for?", ["HyperText Markup Language", "High-level Text Markup Language", "Hyperlink Text Markup Language", "Home Tool Markup Language"], "A", "Easy"),
            ("Which CSS property is used to change text color?", ["text-color", "color", "font-color", "text-style"], "B", "Easy"),
            ("What is the purpose of JavaScript?", ["Styling web pages", "Adding interactivity to web pages", "Creating database tables", "Sending emails"], "B", "Easy"),
            ("Which method is used to select an element by ID in JavaScript?", ["getElementById()", "querySelector()", "getElementsByClass()", "selectById()"], "A", "Easy"),
            ("What is React?", ["A database", "A JavaScript library for building UIs", "A server", "A programming language"], "B", "Medium"),
            ("What is the purpose of CSS media queries?", ["To add JavaScript", "To make responsive designs", "To create animations", "To store data"], "B", "Medium"),
            ("Which HTTP method is used to send data to a server?", ["GET", "POST", "PUT", "DELETE"], "B", "Easy"),
            ("What is the Document Object Model (DOM)?", ["A database", "A programming language", "A representation of HTML structure", "A server"], "C", "Medium"),
            ("Which tag is used to create a hyperlink in HTML?", ["<link>", "<a>", "<href>", "<url>"], "B", "Easy"),
            ("What is the purpose of localStorage in JavaScript?", ["To store data on server", "To store data in browser", "To create cookies", "To send requests"], "B", "Medium"),
            ("What does HTML stand for?", ["HyperText Markup Language", "High-level Text Markup Language", "Hyperlink and Text Markup Language", "Home Tool Markup Language"], "A", "Easy"),
            ("Which HTTP method is used to retrieve data from a server?", ["POST", "PUT", "GET", "DELETE"], "C", "Easy"),
            ("What is the purpose of CSS?", ["To structure web pages", "To style web pages", "To add interactivity", "To store data"], "B", "Easy"),
            ("Which JavaScript framework is developed by Facebook?", ["Angular", "Vue.js", "React", "Ember"], "C", "Medium"),
            ("What is REST API?", ["A database management system", "An architectural style for web services", "A programming language", "A web browser"], "B", "Medium"),
        ],
        "Database": [
            ("What does SQL stand for?", ["Structured Query Language", "Simple Query Language", "Standard Query Language", "System Query Language"], "A", "Easy"),
            ("Which SQL command is used to retrieve data?", ["GET", "SELECT", "FETCH", "RETRIEVE"], "B", "Easy"),
            ("What is a primary key?", ["A foreign key", "A unique identifier for a row", "A table name", "A column type"], "B", "Easy"),
            ("Which SQL clause is used to filter rows?", ["FILTER", "WHERE", "CONDITION", "IF"], "B", "Easy"),
            ("What is normalization?", ["Adding more tables", "Organizing data to reduce redundancy", "Deleting data", "Creating backups"], "B", "Medium"),
            ("Which join returns all rows from both tables?", ["INNER JOIN", "LEFT JOIN", "FULL OUTER JOIN", "RIGHT JOIN"], "C", "Medium"),
            ("What is an index in a database?", ["A table", "A data structure to improve query speed", "A column", "A row"], "B", "Medium"),
            ("Which SQL command is used to update data?", ["MODIFY", "UPDATE", "CHANGE", "ALTER"], "B", "Easy"),
            ("What is ACID in database transactions?", ["A database type", "Properties that guarantee reliability", "A query language", "A table structure"], "B", "Hard"),
            ("Which SQL function is used to count rows?", ["SUM()", "COUNT()", "TOTAL()", "NUMBER()"], "B", "Easy"),
            ("What is a foreign key?", ["A primary key in another table", "A key that references a primary key in another table", "A unique identifier", "An index"], "B", "Medium"),
            ("Which SQL statement is used to delete data from a table?", ["REMOVE", "DELETE", "DROP", "CLEAR"], "B", "Easy"),
            ("What is the purpose of GROUP BY in SQL?", ["To filter rows", "To group rows with same values", "To sort data", "To join tables"], "B", "Medium"),
            ("Which SQL function returns the maximum value?", ["MAX()", "HIGHEST()", "TOP()", "PEAK()"], "A", "Easy"),
            ("What is a transaction in a database?", ["A single query", "A sequence of operations treated as a single unit", "A table", "A view"], "B", "Medium"),
            ("Which SQL clause is used to sort results?", ["ORDER BY", "SORT BY", "ARRANGE BY", "GROUP BY"], "A", "Easy"),
            ("What is a view in SQL?", ["A physical table", "A virtual table based on a query", "A database", "A schema"], "B", "Medium"),
            ("Which SQL operator is used to combine multiple conditions?", ["AND", "PLUS", "WITH", "ALSO"], "A", "Easy"),
            ("What is the difference between DELETE and TRUNCATE?", ["No difference", "TRUNCATE is faster and cannot be rolled back", "DELETE is faster", "TRUNCATE deletes specific rows"], "B", "Hard"),
            ("Which SQL function is used to find the average?", ["AVG()", "MEAN()", "AVERAGE()", "MEDIAN()"], "A", "Easy"),
        ],
        "Java": [
            ("What is the main method signature in Java?", ["public static void main()", "public void main()", "static void main()", "void main()"], "A", "Easy"),
            ("Which keyword is used to inherit a class in Java?", ["extends", "implements", "inherits", "super"], "A", "Easy"),
            ("What is an interface in Java?", ["A class", "A contract that classes can implement", "A variable", "A method"], "B", "Medium"),
            ("Which access modifier is most restrictive?", ["public", "private", "protected", "default"], "B", "Easy"),
            ("What is method overloading?", ["Having multiple methods with same name but different parameters", "Deleting methods", "Renaming methods", "Inheriting methods"], "A", "Medium"),
            ("Which collection class is synchronized?", ["ArrayList", "Vector", "LinkedList", "HashSet"], "B", "Medium"),
            ("What is the super keyword used for?", ["To call parent class methods/constructors", "To create objects", "To delete objects", "To print output"], "A", "Medium"),
            ("Which exception is checked in Java?", ["RuntimeException", "IOException", "NullPointerException", "ArrayIndexOutOfBoundsException"], "B", "Medium"),
            ("What is polymorphism in Java?", ["One name, many forms", "A data type", "A keyword", "A class"], "A", "Medium"),
            ("Which keyword is used to prevent inheritance?", ["final", "static", "private", "abstract"], "A", "Easy"),
            ("What is the difference between == and equals() in Java?", ["No difference", "== compares references, equals() compares values", "equals() compares references", "== compares values"], "B", "Medium"),
            ("Which package contains the Scanner class?", ["java.util", "java.io", "java.lang", "java.net"], "A", "Easy"),
            ("What is a constructor in Java?", ["A method that returns a value", "A special method to initialize objects", "A variable", "A class"], "B", "Easy"),
            ("Which keyword is used to create an object in Java?", ["new", "create", "make", "object"], "A", "Easy"),
            ("What is method overriding?", ["Creating a new method", "Redefining a parent class method in child class", "Deleting a method", "Renaming a method"], "B", "Medium"),
            ("Which data type is used to store whole numbers in Java?", ["float", "double", "int", "char"], "C", "Easy"),
            ("What is the size of int in Java?", ["16 bits", "32 bits", "64 bits", "8 bits"], "B", "Medium"),
            ("Which collection does not allow duplicate elements?", ["ArrayList", "LinkedList", "HashSet", "Vector"], "C", "Easy"),
            ("What is the purpose of try-catch block?", ["To create loops", "To handle exceptions", "To define methods", "To create objects"], "B", "Easy"),
            ("Which keyword is used to exit a loop in Java?", ["exit", "break", "stop", "end"], "B", "Easy"),
        ],
        "Programming": [
            ("What is the time complexity of binary search?", ["O(n)", "O(log n)", "O(n log n)", "O(1)"], "B", "Medium"),
            ("Which data structure follows LIFO principle?", ["Queue", "Stack", "Array", "Linked List"], "B", "Easy"),
            ("What is recursion?", ["A loop", "A function calling itself", "A variable", "A data type"], "B", "Medium"),
            ("Which sorting algorithm has best average time complexity?", ["Bubble Sort", "Quick Sort", "Selection Sort", "Insertion Sort"], "B", "Medium"),
            ("What is a pointer?", ["A variable that stores address", "A data type", "A function", "A loop"], "A", "Hard"),
            ("Which is not a programming paradigm?", ["Object-Oriented", "Functional", "Procedural", "Linear"], "D", "Easy"),
            ("What is the purpose of version control?", ["To compile code", "To track changes in code", "To run programs", "To debug"], "B", "Easy"),
            ("Which algorithm is used for shortest path?", ["BFS", "DFS", "Dijkstra's", "Binary Search"], "C", "Hard"),
            ("What is Big O notation used for?", ["To measure code quality", "To describe algorithm complexity", "To name variables", "To format code"], "B", "Medium"),
            ("Which is a linear data structure?", ["Tree", "Graph", "Array", "Hash Table"], "C", "Easy"),
            
            ("What is the time complexity of binary search?", ["O(n)", "O(log n)", "O(n log n)", "O(1)"], "B", "Medium"),
            ("Which data structure follows LIFO (Last In First Out) principle?", ["Queue", "Stack", "Array", "Linked List"], "B", "Easy"),
            ("What does SQL stand for?", ["Structured Query Language", "Simple Query Language", "Standard Query Language", "System Query Language"], "A", "Easy"),
            ("Which of the following is NOT a programming paradigm?", ["Object-Oriented", "Functional", "Procedural", "Linear"], "D", "Easy"),
            ("What is the purpose of a primary key in a database?", ["To store encrypted data", "To uniquely identify each row", "To improve query performance", "To link tables together"], "B", "Medium"),
        ],
        "General": [
            ("What is the purpose of testing in software development?", ["To write code", "To find bugs", "To design UI", "To deploy"], "B", "Easy"),
            ("Which is a software development methodology?", ["Agile", "Python", "JavaScript", "HTML"], "A", "Easy"),
            ("What is version control?", ["A database", "A system to track code changes", "A programming language", "A server"], "B", "Easy"),
            ("Which is important in code review?", ["Speed", "Code quality and correctness", "Length", "Complexity"], "B", "Medium"),
            ("What is the purpose of documentation?", ["To slow down development", "To explain code and usage", "To hide information", "To confuse users"], "B", "Easy"),
            ("Which is a best practice in coding?", ["Write unreadable code", "Use meaningful variable names", "Ignore errors", "No comments"], "B", "Easy"),
            ("What is debugging?", ["Writing code", "Finding and fixing errors", "Deleting code", "Compiling code"], "B", "Easy"),
            ("Which is important for team collaboration?", ["Working alone", "Clear communication", "Hiding code", "No meetings"], "B", "Easy"),
            ("What is the purpose of APIs?", ["To store data", "To enable communication between systems", "To design UI", "To compile code"], "B", "Medium"),
            ("Which is a software development lifecycle phase?", ["Cooking", "Requirements gathering", "Sleeping", "Eating"], "B", "Easy"),
            
            ("What is the full form of API?", ["Application Programming Interface", "Application Process Integration", "Automated Programming Interface", "Advanced Programming Interface"], "A", "Easy"),
            ("What is version control?", ["A method to track changes in code", "A database system", "A programming language", "A web framework"], "A", "Medium"),
            ("Which of the following is a NoSQL database?", ["MySQL", "PostgreSQL", "MongoDB", "SQLite"], "C", "Medium"),
            ("What is the purpose of unit testing?", ["To test the entire application", "To test individual components", "To test user interface", "To test database connections"], "B", "Medium"),
            ("What is the difference between HTTP and HTTPS?", ["HTTPS is faster", "HTTPS is encrypted", "HTTP is more secure", "No difference"], "B", "Easy"),
        ],
        "Aptitude": [
            ("If 5 workers can build a wall in 10 days, how many days will 10 workers take?", ["5 days", "10 days", "15 days", "20 days"], "A", "Medium"),
            ("A train travels 120 km in 2 hours. What is its speed?", ["60 km/h", "120 km/h", "240 km/h", "30 km/h"], "A", "Easy"),
            ("What is 25% of 200?", ["50", "75", "100", "125"], "A", "Easy"),
            ("If the price of a product increases by 20% and then decreases by 20%, what is the net change?", ["No change", "4% decrease", "4% increase", "20% decrease"], "B", "Medium"),
            ("A number is increased by 30% and then decreased by 30%. What is the net change?", ["No change", "9% decrease", "9% increase", "30% decrease"], "B", "Medium"),
            ("If 3x + 5 = 20, what is the value of x?", ["3", "5", "7", "9"], "B", "Easy"),
            ("What is the square root of 144?", ["10", "12", "14", "16"], "B", "Easy"),
            ("A shopkeeper sells an item for Rs. 1200 at a profit of 20%. What was the cost price?", ["Rs. 1000", "Rs. 1100", "Rs. 1150", "Rs. 1250"], "A", "Medium"),
            ("If the ratio of A to B is 3:4 and B is 20, what is A?", ["12", "15", "18", "20"], "B", "Easy"),
            ("What is the average of 10, 20, 30, 40, and 50?", ["25", "30", "35", "40"], "B", "Easy"),
            # Additional Aptitude questions
            ("If a car travels 240 km in 4 hours, what is its average speed?", ["50 km/h", "60 km/h", "70 km/h", "80 km/h"], "B", "Easy"),
            ("What is 15% of 300?", ["30", "45", "50", "60"], "B", "Easy"),
            ("If 2x - 8 = 12, what is the value of x?", ["8", "10", "12", "14"], "B", "Easy"),
            ("A rectangle has length 8 cm and width 5 cm. What is its area?", ["13 cm²", "26 cm²", "40 cm²", "45 cm²"], "C", "Easy"),
            ("What is the cube of 3?", ["6", "9", "27", "81"], "C", "Easy"),
            ("If 4 workers complete a task in 6 days, how many workers are needed to complete it in 3 days?", ["6", "8", "10", "12"], "B", "Medium"),
            ("What is the sum of first 10 natural numbers?", ["45", "50", "55", "60"], "C", "Medium"),
            ("If a number is multiplied by 5 and then 10 is added, the result is 35. What is the number?", ["3", "5", "7", "9"], "B", "Medium"),
            ("What is the value of 2³ × 3²?", ["18", "36", "54", "72"], "D", "Medium"),
            ("A discount of 15% on an item costs Rs. 850. What is the original price?", ["Rs. 950", "Rs. 1000", "Rs. 1050", "Rs. 1100"], "B", "Medium"),
        ],
        "Reasoning": [
            ("Complete the series: 2, 4, 8, 16, ?", ["24", "32", "28", "30"], "B", "Easy"),
            ("If all roses are flowers and some flowers are red, which statement is true?", ["All roses are red", "Some roses are red", "No roses are red", "Cannot be determined"], "D", "Medium"),
            ("A is B's brother. C is B's mother. D is C's father. What is A to D?", ["Son", "Grandson", "Nephew", "Brother"], "B", "Medium"),
            ("Complete the series: 5, 10, 15, 20, ?", ["25", "30", "35", "40"], "A", "Easy"),
            ("If Monday is the first day, what day is the 15th day?", ["Monday", "Tuesday", "Wednesday", "Thursday"], "A", "Easy"),
            ("Find the odd one out: Apple, Orange, Banana, Carrot", ["Apple", "Orange", "Banana", "Carrot"], "D", "Easy"),
            ("If CAT is coded as 3120, how is DOG coded?", ["4157", "4156", "4158", "4159"], "A", "Medium"),
            ("A clock shows 3:15. What is the angle between the hour and minute hands?", ["0°", "7.5°", "15°", "30°"], "B", "Hard"),
            ("If RED is to ROSE, then BLUE is to?", ["SKY", "OCEAN", "FLOWER", "COLOR"], "A", "Medium"),
            ("Complete: 1, 4, 9, 16, ?", ["20", "25", "30", "36"], "B", "Easy"),
            # Additional Reasoning questions
            ("Complete the series: 3, 6, 12, 24, ?", ["36", "48", "42", "54"], "B", "Easy"),
            ("Find the odd one out: Python, Java, C++, HTML", ["Python", "Java", "C++", "HTML"], "D", "Easy"),
            ("If BOOK is coded as 2151511, how is PEN coded?", ["16514", "16515", "16516", "16517"], "A", "Medium"),
            ("A is taller than B, B is taller than C. Who is the tallest?", ["A", "B", "C", "Cannot be determined"], "A", "Easy"),
            ("Complete the series: 1, 3, 6, 10, ?", ["12", "15", "18", "20"], "B", "Medium"),
            ("If all dogs are animals and some animals are pets, which statement is true?", ["All dogs are pets", "Some dogs are pets", "No dogs are pets", "Cannot be determined"], "D", "Medium"),
            ("Find the odd one out: Circle, Square, Triangle, Rectangle", ["Circle", "Square", "Triangle", "Rectangle"], "A", "Easy"),
            ("If 5 is to 25, then 7 is to?", ["35", "42", "49", "56"], "C", "Easy"),
            ("Complete: 2, 6, 12, 20, ?", ["24", "30", "36", "42"], "B", "Medium"),
            ("A clock shows 6:30. What is the angle between the hour and minute hands?", ["0°", "15°", "30°", "45°"], "B", "Hard"),
        ],
        "English": [
            ("Choose the correct spelling:", ["Accomodate", "Accommodate", "Acommodate", "Accomadate"], "B", "Easy"),
            ("What is the synonym of 'Benevolent'?", ["Cruel", "Kind", "Angry", "Sad"], "B", "Medium"),
            ("What is the antonym of 'Transparent'?", ["Clear", "Opaque", "Visible", "Bright"], "B", "Easy"),
            ("Choose the correct sentence:", ["I have went to the store", "I have gone to the store", "I have go to the store", "I have going to the store"], "B", "Easy"),
            ("What is the past tense of 'Run'?", ["Runned", "Ran", "Run", "Running"], "B", "Easy"),
            ("Fill in the blank: She is _____ than her sister.", ["tall", "taller", "tallest", "more tall"], "B", "Easy"),
            ("What is the plural of 'Child'?", ["Childs", "Children", "Childes", "Child"], "B", "Easy"),
            ("Choose the correct article: ___ apple a day keeps the doctor away.", ["A", "An", "The", "No article"], "B", "Easy"),
            ("What does 'Procrastinate' mean?", ["To do immediately", "To delay", "To hurry", "To complete"], "B", "Medium"),
            ("Identify the error: 'The team are playing well.'", ["team", "are", "playing", "well"], "B", "Medium"),
            # Additional English questions
            ("Choose the correct spelling:", ["Seperate", "Separate", "Seperrate", "Separete"], "B", "Easy"),
            ("What is the synonym of 'Diligent'?", ["Lazy", "Hardworking", "Slow", "Careless"], "B", "Medium"),
            ("What is the antonym of 'Optimistic'?", ["Happy", "Pessimistic", "Hopeful", "Positive"], "B", "Easy"),
            ("Choose the correct sentence:", ["He don't like coffee", "He doesn't like coffee", "He doesn't likes coffee", "He don't likes coffee"], "B", "Easy"),
            ("What is the past tense of 'Write'?", ["Writed", "Wrote", "Written", "Writing"], "B", "Easy"),
            ("Fill in the blank: This is the _____ book I have ever read.", ["good", "better", "best", "goodest"], "C", "Easy"),
            ("What is the plural of 'Mouse'?", ["Mouses", "Mice", "Mouse", "Mices"], "B", "Easy"),
            ("Choose the correct preposition: The book is _____ the table.", ["in", "on", "at", "by"], "B", "Easy"),
            ("What does 'Ambiguous' mean?", ["Clear", "Unclear or having multiple meanings", "Simple", "Complex"], "B", "Medium"),
            ("Identify the error: 'Neither of the students were present.'", ["Neither", "of", "were", "present"], "C", "Medium"),
        ]
    }
    
    # Get templates for the domain, or use General if domain not found
    templates = question_templates.get(domain, question_templates["General"])
    
    # Distribution: 70% domain-related, 30% aptitude/reasoning/English
    num_domain_questions = int(num_questions * 0.7)
    num_non_domain_questions = num_questions - num_domain_questions
    
    # Get non-domain templates (Aptitude, Reasoning, English)
    non_domain_templates = []
    for non_domain in ["Aptitude", "Reasoning", "English"]:
        if non_domain in question_templates:
            non_domain_templates.extend(question_templates[non_domain])
    
    # Shuffle templates for randomness (ensures different questions each time)
    import random
    random.shuffle(templates)
    random.shuffle(non_domain_templates)
    
    # Collect domain questions (70%) - randomly select from shuffled templates
    domain_question_list = []
    selected_indices = set()
    for i in range(min(num_domain_questions, len(templates))):
        # Use random selection to ensure variety
        idx = random.randint(0, len(templates) - 1)
        while idx in selected_indices and len(selected_indices) < len(templates):
            idx = random.randint(0, len(templates) - 1)
        selected_indices.add(idx)
        
        template = templates[idx]
        question_text, options, correct, difficulty = template
        
        # Add slight variation to question text to make it unique (if needed)
        # This ensures each interview gets different questions even from templates
        domain_question_list.append({
            "question_text": question_text,
            "option_a": options[0],
            "option_b": options[1],
            "option_c": options[2],
            "option_d": options[3],
            "correct_option": correct,
            "difficulty": difficulty,
            "domain": domain
        })
    
    # Collect non-domain questions (30%) - randomly select from shuffled templates
    non_domain_question_list = []
    selected_non_domain_indices = set()
    for i in range(min(num_non_domain_questions, len(non_domain_templates))):
        idx = random.randint(0, len(non_domain_templates) - 1)
        while idx in selected_non_domain_indices and len(selected_non_domain_indices) < len(non_domain_templates):
            idx = random.randint(0, len(non_domain_templates) - 1)
        selected_non_domain_indices.add(idx)
        
        template = non_domain_templates[idx]
        question_text, options, correct, difficulty = template
        
        # Determine which non-domain category this belongs to
        question_domain = "General"
        for check_domain in ["Aptitude", "Reasoning", "English"]:
            if check_domain in question_templates:
                if any(t[0] == question_text for t in question_templates[check_domain]):
                    question_domain = check_domain
                    break
        
        non_domain_question_list.append({
            "question_text": question_text,
            "option_a": options[0],
            "option_b": options[1],
            "option_c": options[2],
            "option_d": options[3],
            "correct_option": correct,
            "difficulty": difficulty,
            "domain": question_domain
        })
    
    # Combine and shuffle final questions
    questions = domain_question_list + non_domain_question_list
    random.shuffle(questions)
    
    return questions[:num_questions]




