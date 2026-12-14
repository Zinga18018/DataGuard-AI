# app.py
import streamlit as st
import pandas as pd
from ydata_profiling import ProfileReport
import requests
import json
import os
from ai_integration import get_llm_recommendations_structured, display_fixes_structured
import streamlit.components.v1 as components

# Ollama API configuration
OLLAMA_API_URL = "http://localhost:11434/api/generate"

def query_ollama(prompt, model="mistral"):
    try:
        payload = {
            "model": model,
            "prompt": prompt,
            "stream": False
        }
        response = requests.post(OLLAMA_API_URL, json=payload)
        response.raise_for_status()
        return response.json()["response"]
    except Exception as e:
        st.error(f"Error querying Ollama API: {str(e)}")
        return None

# --- Page Configuration ---
st.set_page_config(layout="wide", page_title="FixMyData", page_icon="📊")

# --- Helper Function for Data Issue Extraction (as provided, can be expanded) ---
def extract_data_issues(profile_json_data, df_original):
    issues = {"general": {}, "variables": {}}
    try:
        # General stats
        issues["general"]["n_variables"] = profile_json_data["table"]["n_var"]
        issues["general"]["n_observations"] = profile_json_data["table"]["n"]
        issues["general"]["missing_cells"] = profile_json_data["table"]["n_cells_missing"]
        issues["general"]["missing_cells_perc"] = profile_json_data["table"]["p_cells_missing"]
        issues["general"]["duplicate_rows"] = profile_json_data["table"]["n_duplicates"]
        issues["general"]["duplicate_rows_perc"] = profile_json_data["table"]["p_duplicates"]

        # Per-variable issues
        for var_name, var_details in profile_json_data["variables"].items():
            var_issues = {}
            if var_details.get("p_missing", 0) > 0.01 : # Report if > 1% missing
                var_issues["missing_percentage"] = round(var_details["p_missing"] * 100, 2)
            if var_details.get("p_zeros", 0) > 0.6:  # If > 60% are zeros
                var_issues["high_zeros_percentage"] = round(var_details["p_zeros"] * 100, 2)
            skewness = var_details.get("skewness")
            if skewness is not None and (skewness > 2 or skewness < -2): # Higher threshold for skewness
                var_issues["high_skewness"] = round(skewness, 2)
            
            # Basic outlier heuristic (can be expanded)
            if "iqr" in var_details: # Check if IQR is calculated (numeric types)
                q1 = var_details.get("q_25")
                q3 = var_details.get("q_75")
                iqr = var_details.get("iqr")
                min_val = var_details.get("min")
                max_val = var_details.get("max")
                if q1 is not None and q3 is not None and iqr is not None and min_val is not None and max_val is not None:
                    lower_bound = q1 - 1.5 * iqr
                    upper_bound = q3 + 1.5 * iqr
                    # This is a simplified check; ydata-profiling itself flags outliers in its report
                    if min_val < lower_bound or max_val > upper_bound:
                         var_issues["potential_outliers_detected_by_iqr_rule"] = True
            
            profile_type = var_details.get("type")
            if var_name in df_original.columns: # Ensure column exists in DataFrame
                pandas_type = str(df_original[var_name].dtype)
                if profile_type == "Categorical" and not pd.api.types.is_string_dtype(df_original[var_name]) and not pd.api.types.is_categorical_dtype(df_original[var_name]):
                    var_issues["potential_type_mismatch"] = f"Profiled as {profile_type} but pandas dtype is {pandas_type}"
                elif profile_type == "Numeric" and not pd.api.types.is_numeric_dtype(df_original[var_name]):
                    var_issues["potential_type_mismatch"] = f"Profiled as {profile_type} but pandas dtype is {pandas_type}"
                elif profile_type == "Unsupported" and var_details.get("check_mixed_type", {}).get("mixed_type", False):
                     var_issues["mixed_data_types"] = True


            if var_issues:
                issues["variables"][var_name] = var_issues
        if not issues["general"] and not issues["variables"]:
            return {"message": "No major data quality issues automatically flagged by basic checks. Review the full profile for details."}
        return issues
    except KeyError as e:
        st.warning(f"KeyError while parsing profile JSON: {e}. Structure might have changed or key is missing. Some issues may not be extracted.")
        issues["error"] = f"Could not fully parse profiling report due to KeyError: {e}"
        return issues
    except Exception as e:
        st.error(f"Unexpected error extracting data issues: {e}")
        issues["error"] = f"Unexpected error: {e}"
        return issues

# --- Caching Functions ---
@st.cache_data(max_entries=5, show_spinner="Loading data...")
def load_data(uploaded_file):
    if uploaded_file.name.endswith('.csv'):
        df = pd.read_csv(uploaded_file, on_bad_lines='skip', low_memory=False)
    elif uploaded_file.name.endswith(('.xls', '.xlsx')):
        df = pd.read_excel(uploaded_file, engine='openpyxl')
    else:
        st.error("Unsupported file type. Please upload a CSV or Excel file.")
        return None
    return df

@st.cache_resource(max_entries=5, show_spinner="Generating data profile... this can take a moment.")
def generate_profile(_df, title="Data Profiling Report"):
    if _df is None or _df.empty:
        return None
    try:
        profile = ProfileReport(_df, title=title, explorative=True, lazy=False,
                                progress_bar=True) # Ensure ydata-profiling uses its progress bar if possible
        return profile
    except Exception as e:
        st.error(f"Error during profile generation: {e}")
        return None

# --- Session State Initialization ---
def init_session_state():
    defaults = {
        'profile_report': None,
        'df_original': None,
        'data_issues_summary': None,
        'llm_recommendations': None,
        'file_uploader_key': 0,
        'last_uploaded_filename': None,
        'data_loaded': False,
        'ollama_available': None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value

init_session_state()

# --- Custom CSS for Modern Look ---
st.markdown("""
<style>
.reportview-container {
    background: #1E1E1E;
    color: #D4D4D4;
}
.sidebar .sidebar-content {
    background: #2D2D2D;
    color: #D4D4D4;
}
h1, h2, h3, h4, h5, h6 {
    color: #569CD6;
}
.stButton>button {
    background-color: #007ACC;
    color: white;
    border-radius: 4px;
    border: none;
    padding: 10px 15px;
    font-size: 1em;
    margin-right: 5px;
}
.stButton>button:hover {
    background-color: #005f99;
    color: white;
}
.stExpander>div>div>div>p {
    font-weight: bold;
}
/* Style for info/warning/error boxes */
.stAlert > div > div:first-child {
    padding: 1rem;
}
</style>
""", unsafe_allow_html=True)

# --- Main App Logic ---
st.title("FixMyData: Data Quality Assistant")

# Check if Ollama is running
if st.session_state.ollama_available is None:
    try:
        response = requests.get("http://localhost:11434/api/tags")
        st.session_state.ollama_available = True
    except:
        st.session_state.ollama_available = False
        st.warning("⚠️ **Ollama is not running.** Please start Ollama to enable AI features.")

# --- Sidebar for Upload and Controls ---
with st.sidebar:
    st.header("1. Upload & Profile")
    uploaded_file = st.file_uploader(
        "Upload your CSV or Excel file",
        type=["csv", "xlsx", "xls"],
        key=f"file_uploader_{st.session_state.file_uploader_key}"
    )

    if uploaded_file is not None:
        if uploaded_file.name != st.session_state.last_uploaded_filename:
            st.session_state.last_uploaded_filename = uploaded_file.name
            try:
                df = load_data(uploaded_file)
                if df is not None:
                    st.session_state.df_original = df.copy()
                    st.session_state.data_loaded = True
                    st.session_state.profile_report = None
                    st.session_state.data_issues_summary = None
                    st.session_state.llm_recommendations = None
                    st.success(f"File '{uploaded_file.name}' loaded successfully!")
                    st.rerun()
                else:
                    st.session_state.data_loaded = False
            except Exception as e:
                st.error(f"Error reading file: {e}")
                st.session_state.df_original = None
                st.session_state.data_loaded = False
                st.session_state.file_uploader_key += 1
                st.rerun()

    if st.session_state.data_loaded and st.session_state.df_original is not None:
        if st.button("Generate Data Profile", key="profile_button", help="Analyzes data to identify quality issues. This may take time for large datasets."):
            if st.session_state.df_original is not None and not st.session_state.df_original.empty:
                st.session_state.profile_report = generate_profile(st.session_state.df_original, title=f"Profiling Report for {st.session_state.last_uploaded_filename}")
                if st.session_state.profile_report:
                    st.success("Profiling complete!")
                    try:
                        report_json = st.session_state.profile_report.to_json()
                        report_data = json.loads(report_json)
                        st.session_state.data_issues_summary = extract_data_issues(report_data, st.session_state.df_original)

                        # Automatically get AI recommendations after extracting issues if Ollama is available and issues were found
                        if st.session_state.ollama_available and st.session_state.data_issues_summary and "error" not in st.session_state.data_issues_summary and "message" not in st.session_state.data_issues_summary:
                            with st.spinner("Consulting AI for explanations and fixes... This may take a moment."):
                                st.session_state.llm_recommendations = get_llm_recommendations_structured(st.session_state.data_issues_summary)
                                if st.session_state.llm_recommendations:
                                     st.success("AI recommendations received!")
                                else:
                                    st.error("Failed to get recommendations from AI after profiling. Check error messages in AI Interaction Details.")

                    except Exception as e:
                        st.warning(f"Could not extract detailed issue summary from JSON report: {e}")
                        st.session_state.data_issues_summary = {"error": f"Could not auto-extract issues: {e}"}
                    st.rerun()
                else:
                    st.error("Failed to generate data profile. Check data format or content.")
            else:
                st.warning("Cannot generate profile. DataFrame is empty or not loaded.")
    else:
        st.info("Upload a data file to begin.")

# --- Main Area for Displaying Information ---
if not st.session_state.data_loaded:
    st.markdown("### Welcome to FixMyData!")
    st.markdown("I'm your AI-powered assistant to help you identify and fix data quality issues.")
    st.markdown("**Get started:**")
    st.markdown("1.  **Upload your CSV or Excel file** using the sidebar.")
    st.markdown("2.  Click **'Generate Data Profile'** to analyze your data.")
    st.markdown("3.  Review the **AI Diagnosis & Fixes** to improve your dataset.")
    if not st.session_state.ollama_available:
         st.warning("Remember to start your **Ollama** service to enable AI features.")

if st.session_state.data_loaded and st.session_state.df_original is not None:
    tab_titles = ["Original Data", "Profiling Report", "AI Diagnosis & Fixes"]

    tabs = st.tabs(tab_titles)

    # Display content for each tab using indices
    with tabs[0]: # Original Data
        st.subheader(f"Preview of Original Data: `{st.session_state.last_uploaded_filename}`")
        st.dataframe(st.session_state.df_original.head(100), height=400, use_container_width=True)
        st.write(f"Shape: {st.session_state.df_original.shape[0]} rows, {st.session_state.df_original.shape[1]} columns")

    with tabs[1]: # Profiling Report
        st.subheader("Data Profiling Insights")
        if st.session_state.profile_report:
            st.info("The profiling report provides a comprehensive overview of your data. Key insights are used by the AI for recommendations.")

            profile_html = st.session_state.profile_report.to_html()
            components.html(profile_html, height=800, scrolling=True)

            if st.download_button(label="Download Full HTML Report",
                                 data=profile_html,
                                 file_name=f"{st.session_state.last_uploaded_filename}_profiling_report.html",
                                 mime="text/html"):
                st.balloons()

            st.markdown("----")
            st.markdown("**Download Report as PDF (Requires wkhtmltopdf):**")
            st.warning("To download the report as PDF, you need to have **wkhtmltopdf** installed on your system and added to your PATH.")
            st.markdown("Download wkhtmltopdf from [https://wkhtmltopdf.org/downloads.html](https://wkhtmltopdf.org/downloads.html)")

            try:
                import pdfkit
                html_path = f"{st.session_state.last_uploaded_filename}_profiling_report.html"
                with open(html_path, "w", encoding="utf-8") as f:
                    f.write(profile_html)

                # Example path, user might need to change
                path_wkhtmltopdf = r'C:\Program Files\wkhtmltopdf\bin\wkhtmltopdf.exe'
                config = pdfkit.configuration(wkhtmltopdf=path_wkhtmltopdf)

                try:
                    pdf_output = pdfkit.from_file(html_path, False, configuration=config)
                    st.download_button(
                        label="Download Full PDF Report",
                        data=pdf_output,
                        file_name=f"{st.session_state.last_uploaded_filename}_profiling_report.pdf",
                        mime="application/pdf"
                    )
                except Exception as pdf_e:
                    st.error(f"Error generating PDF: {pdf_e}. Make sure wkhtmltopdf is installed and in your system\'s PATH, or update the path in the code.")
                finally:
                    if os.path.exists(html_path):
                        os.remove(html_path)

            except ImportError:
                st.warning("Python library `pdfkit` not found. Install it (`pip install pdfkit`) to enable PDF downloads.")
            except Exception as e:
                 st.error(f"An unexpected error occurred during PDF setup: {e}")

            st.markdown("---")
            st.markdown("#### Extracted Data Issues Summary:")
            if st.session_state.data_issues_summary:
                 if "message" in st.session_state.data_issues_summary:
                     st.success(st.session_state.data_issues_summary["message"])
                 elif "error" in st.session_state.data_issues_summary:
                     st.error(f"Error extracting issues: {st.session_state.data_issues_summary['error']}")
                 else:
                    st.info("No issues automatically summarized yet, or profile not generated.")
            else:
                st.info("No issues automatically summarized yet, or profile not generated.")


        elif 'profile_button' in st.session_state and st.session_state.profile_button:
            st.warning("Profiling report is being generated or an error occurred. Please check notifications.")
        else:
            st.info("Click 'Generate Data Profile' in the sidebar to view the report and enable AI diagnosis.")


    with tabs[2]: # AI Diagnosis & Fixes
        st.subheader("AI-Powered Diagnosis & Recommendations")
        if not st.session_state.ollama_available:
            st.error("AI features are disabled. Ollama is not running.")
        elif st.session_state.data_issues_summary and "error" not in st.session_state.data_issues_summary and "message" not in st.session_state.data_issues_summary :
            st.markdown("##### Summary of Detected Data Issues (used for AI):")
            if isinstance(st.session_state.data_issues_summary, dict):
                for section, content in st.session_state.data_issues_summary.items():
                    if content:
                        st.markdown(f"**{section.capitalize()}:**")
                        if isinstance(content, dict):
                            for key, value in content.items():
                                st.markdown(f"- **{key.replace('_', ' ').title()}**: {value if not isinstance(value, dict) else json.dumps(value)}")
                        else:
                             st.markdown(f"- {content}")


            if st.session_state.llm_recommendations:
                st.markdown("--- \n#### AI Recommended Fixes:")
                display_fixes_structured(st.session_state.llm_recommendations)
            elif st.session_state.ollama_available:
                 st.info("Click 'Get AI Recommendations' after generating a profile to see suggestions here.")

            elif st.session_state.data_issues_summary and "message" in st.session_state.data_issues_summary:
                st.success(st.session_state.data_issues_summary["message"] + " No specific issues were sent to the AI for recommendations.")
            elif st.session_state.profile_report:
                st.warning("Could not automatically extract a summary of issues for the AI, or summary indicates no major issues. Please review the full profiling report. AI recommendations may be limited.")
            else:
                st.info("Please generate a data profile first to enable AI diagnosis.")



# Final check if DataFrame couldn't be loaded (e.g., unsupported format not caught by uploader type)
if uploaded_file is not None and not st.session_state.data_loaded :
    st.error("Could not load the DataFrame. Please check the file format or content, or try a different file.")