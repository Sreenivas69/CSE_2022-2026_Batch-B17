from transformers import AutoModelForCausalLM, AutoTokenizer, pipeline

model_name = "meta-llama/Meta-Llama-3-8B-Instruct"  # or any HF model id
tok = AutoTokenizer.from_pretrained(model_name)
model = AutoModelForCausalLM.from_pretrained(model_name, device_map="auto")

generator = pipeline("text-generation", model=model, tokenizer=tok)
out = generator("Write a short paragraph about quantum computing:", 
                max_length=150, do_sample=True, temperature=0.7)
print(out[0]["generated_text"])
