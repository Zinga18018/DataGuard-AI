import streamlit as st
import json
import requests
from typing import List, Dict, Any, Union
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

def get_llm_recommendations_structured(issues_summary_str: Union[str, Dict[str, Any]]) -> List[Dict[str, str]]:
    """
    Sends data issues to Ollama and gets structured recommendations.
    Args:
        issues_summary_str: Dictionary or string containing data quality issues
    Returns:
        List of dictionaries containing recommendations
    """
    try:
        # Check if Ollama is running
        response = requests.get("http://localhost:11434/api/tags")
        response.raise_for_status()
    except Exception as e:
        st.error(f"Error connecting to Ollama: {e}. Please ensure Ollama is running.")
        return []

    if isinstance(issues_summary_str, dict):
        issues_summary_str = json.dumps(issues_summary_str, indent=2)

    prompt = f"""
You are an expert Data Quality Analyst AI. I have a dataset with the following issues:

{issues_summary_str}

For each distinct issue, please provide a clear and detailed response with:
- "title": A concise, descriptive title summarizing the issue and the suggested action (e.g., "Handle Missing Values in 'Age' Column").
- "explanation": A helpful explanation in a conversational tone about why this specific issue is a problem for data analysis or modeling.
- "fix_description": A recommended fix written in plain English that a non-technical person can understand. Clearly state any assumptions made (e.g., "filling missing ages with the median").
- "code": A Python code snippet using pandas to implement the fix. The DataFrame is always named `df`. Ensure the code is self-contained and directly applicable. For example, if a column needs to be targeted, include it in the code (e.g., `df['column_name'] = ...`). If the fix involves calculations like median or mean, show how to calculate it and apply it.
- "affected_columns": A list of column names that this fix would primarily affect. If it's a general fix (like dropping duplicates), this can be an empty list or `["all"]`.

It is CRUCIAL that your output is a valid JSON list of dictionaries, like this:
[
  {{
    "title": "Example: Impute Missing Age Data",
    "explanation": "Missing age data can skew analysis results and prevent some machine learning models from working correctly. It's important to handle these missing values appropriately.",
    "fix_description": "We can fill the missing 'Age' values with the median age of the dataset. The median is often a good choice as it's less sensitive to outliers than the mean.",
    "code": "median_age = df['Age'].median()\\ndf['Age'].fillna(median_age, inplace=True)",
    "affected_columns": ["Age"]
  }},
  {{
    "title": "Example: Remove Duplicate Rows",
    "explanation": "Duplicate rows can inflate dataset size and lead to incorrect statistical summaries and biased model training.",
    "fix_description": "We will remove rows that are exact duplicates across all columns, keeping the first occurrence.",
    "code": "df.drop_duplicates(inplace=True)",
    "affected_columns": ["all"]
  }}
]
Ensure that the JSON is well-formed and contains no extra text before or after the list.
Try to maintain context. If a previous fix might affect a subsequent one, briefly mention it if relevant.
"""

    @retry(
        wait=wait_exponential(multiplier=1, min=2, max=60),
        stop=stop_after_attempt(3),
        retry=retry_if_exception_type((requests.exceptions.RequestException))
    )
    def call_ollama_api():
        payload = {
            "model": "mistral",
            "prompt": prompt,
            "stream": False
        }
        response = requests.post("http://localhost:11434/api/generate", json=payload)
        response.raise_for_status()
        return response.json()["response"]

    try:
        response_text = call_ollama_api().strip()

        with st.expander("View AI Interaction Details (Debug)", expanded=False):
            st.write("**Prompt sent to AI:**")
            st.code(prompt, language='markdown')
            st.write("**Raw response from AI:**")
            st.code(response_text, language='json')

        # Attempt to parse the JSON
        # Sometimes the model might still wrap the JSON in ```json ... ``` or have introductory text.
        if response_text.startswith("```json"):
            response_text = response_text[len("```json"):]
            if response_text.endswith("```"):
                response_text = response_text[:-len("```")]
        response_text = response_text.strip()

        parsed_response = json.loads(response_text)

        # The prompt asks for a list directly, but some models might wrap it in a key like "recommendations"
        if isinstance(parsed_response, dict) and len(parsed_response.keys()) == 1:
            # If it's a dict with one key, assume the list is the value of that key
            # This handles cases where the model might output {"recommendations": [...]}
            potential_list = next(iter(parsed_response.values()))
            if isinstance(potential_list, list):
                return potential_list
        elif isinstance(parsed_response, list):
             return parsed_response # Expected format
        else:
            st.error("AI response was valid JSON, but not in the expected list format. Trying to adapt...")
            # Attempt to find a list within the JSON structure if possible (heuristic)
            if isinstance(parsed_response, dict):
                for key, value in parsed_response.items():
                    if isinstance(value, list) and len(value) > 0 and isinstance(value[0], dict):
                        st.warning(f"Found a list under key '{key}'. Using this list for recommendations.")
                        return value
            st.error("Could not adapt the AI's JSON response to the expected list of recommendations. Please check the debug output.")
            return []

    except json.JSONDecodeError as json_e:
        st.error(f"Error decoding JSON response from AI: {json_e}")
        st.error("The AI's response was not valid JSON. Please check the raw response in the debug section above.")
        return []
    except requests.exceptions.RequestException as req_e:
        st.error(f"Ollama API Error: {req_e}. This might be due to server issues or invalid requests.")
        return []
    except Exception as e:
        st.error(f"An unexpected error occurred while calling Ollama API: {e}")
        st.error(f"Type of error: {type(e)}")
        return []


def display_fixes_structured(fixes_list: List[Dict[str, Any]]) -> None:
    """Display AI recommendations as plain text; never execute their code."""
    if not fixes_list:
        st.warning("No AI recommendations available to review.")
        return

    st.info("Suggestions are for review only. DataGuard does not execute Python or modify your data.")
    required = {"title", "explanation", "fix_description", "code", "affected_columns"}
    for i, fix in enumerate(fixes_list, 1):
        if not isinstance(fix, dict) or not required.issubset(fix) or not isinstance(fix["code"], str):
            st.warning(f"Recommendation {i} is malformed and was skipped.")
            continue
        with st.expander(f"Recommendation {i}"):
            st.text(str(fix["title"]))
            st.text(f"Why this is an issue: {fix['explanation']}")
            st.text(f"Suggested fix: {fix['fix_description']}")
            st.text(f"Affected columns: {fix['affected_columns']}")
            st.code(fix["code"], language="python")
