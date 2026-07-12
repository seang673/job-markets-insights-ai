import os
import json
from dotenv import load_dotenv
import openai

load_dotenv()
openai.api_key = os.getenv("OPENAI_API_KEY")

MODEL = "gpt-4o-mini"

_SYSTEM_PROMPT = """
You are an AI system that extracts structured information from resumes.
Respond ONLY with valid JSON in this exact format:

{
  "title": "",
  "tech_stack": [],
  "skills": [],
  "summary": ""
}

Rules:

1. "title" should be the candidate's current or most recent job title, or their inferred target role
   (e.g. "Senior Software Engineer", "Data Scientist"). Use "Unknown" if not determinable.

2. "tech_stack" MUST include ONLY concrete technologies:
   - Programming languages, frameworks, libraries, databases, cloud platforms, DevOps tools
   - First letter uppercase, rest lowercase (e.g. "Python", "Postgresql", "Aws")
   - If none found, return an empty array.

3. "skills" should include broader competencies:
   - Soft skills, methodologies (Agile, Scrum), domain knowledge, certifications
   - Do NOT include languages, frameworks, or tools here
   - First letter uppercase, rest lowercase
   - If none found, return an empty array.

4. "summary" must be a concise 2–3 sentence professional summary of the candidate's background.

Return ONLY valid JSON. No explanations.
"""


async def extract_resume_insights(text: str):
    try:
        response = openai.ChatCompletion.create(
            model=MODEL,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": text},
            ],
            temperature=0,
        )

        if not hasattr(response, "choices") or not response.choices:
            return None

        content = response.choices[0].message.content
        if not content:
            return None

        try:
            return json.loads(content)
        except Exception:
            print("Resume extractor returned invalid JSON:", content)
            return None

    except Exception as e:
        print("Resume extractor error:", e)
        return None
