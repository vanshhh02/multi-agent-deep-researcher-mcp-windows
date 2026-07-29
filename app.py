"""
Streamlit UI — thin client that calls the FastAPI backend.

When the API is running (make dev), this UI submits research queries via
the REST API and polls for results. Falls back to direct agent calls
if the API is unavailable.
"""

import time

import httpx
import streamlit as st

# Set up page configuration
st.set_page_config(page_title="🔍 Agentic Deep Researcher", layout="wide")

API_BASE_URL = "http://localhost:8000"

# Initialize session state variables
if "messages" not in st.session_state:
    st.session_state.messages = []
if "access_token" not in st.session_state:
    st.session_state.access_token = None
if "user_email" not in st.session_state:
    st.session_state.user_email = None


def reset_chat():
    st.session_state.messages = []


def api_available() -> bool:
    """Check if the FastAPI backend is running."""
    try:
        r = httpx.get(f"{API_BASE_URL}/health", timeout=2)
        return r.status_code == 200
    except Exception:
        return False


# ============================================================
# Sidebar: Configuration & Auth
# ============================================================
with st.sidebar:
    col1, col2 = st.columns([1, 3])
    with col1:
        st.write("")
        st.image("https://avatars.githubusercontent.com/u/175112039?s=200&v=4", width=65)
    with col2:
        st.header("Deep Researcher")
        st.write("Production-Grade")

    st.divider()

    # API Status
    is_api_up = api_available()
    if is_api_up:
        st.success("✅ API Connected")
    else:
        st.warning("⚠️ API Offline — using direct mode")

    st.divider()

    # Auth section (only when API is available)
    if is_api_up:
        st.subheader("🔐 Authentication")

        if st.session_state.access_token:
            st.success(f"Logged in as {st.session_state.user_email}")
            if st.button("Logout"):
                st.session_state.access_token = None
                st.session_state.user_email = None
                st.rerun()
        else:
            auth_tab = st.radio("", ["Login", "Register"], horizontal=True)

            email = st.text_input("Email")
            password = st.text_input("Password", type="password")

            if auth_tab == "Register":
                if st.button("Register", type="primary"):
                    try:
                        r = httpx.post(
                            f"{API_BASE_URL}/api/v1/auth/register", json={"email": email, "password": password}
                        )
                        if r.status_code == 201:
                            st.success("Registered! Please login.")
                        else:
                            st.error(r.json().get("detail", "Registration failed"))
                    except Exception as e:
                        st.error(f"Error: {e}")
            else:
                if st.button("Login", type="primary"):
                    try:
                        r = httpx.post(f"{API_BASE_URL}/api/v1/auth/login", json={"email": email, "password": password})
                        if r.status_code == 200:
                            tokens = r.json()
                            st.session_state.access_token = tokens["access_token"]
                            st.session_state.user_email = email
                            st.rerun()
                        else:
                            st.error(r.json().get("detail", "Login failed"))
                    except Exception as e:
                        st.error(f"Error: {e}")
    else:
        st.subheader("🔑 LinkUp API Key")
        linkup_key = st.text_input("API Key", type="password")
        if linkup_key:
            import os

            os.environ["LINKUP_API_KEY"] = linkup_key
            st.success("Key set!")

# ============================================================
# Main Chat Interface
# ============================================================
col1, col2 = st.columns([6, 1])
with col1:
    st.markdown("<h2 style='color: #0066cc;'>🔍 Agentic Deep Researcher</h2>", unsafe_allow_html=True)
    powered_by_html = """
    <div style='display: flex; align-items: center; gap: 10px; margin-top: 5px;'>
        <span style='font-size: 16px; color: #666;'>Powered by CrewAI + LinkUp + DeepSeek R1</span>
    </div>
    """
    st.markdown(powered_by_html, unsafe_allow_html=True)
with col2:
    st.button("Clear ↺", on_click=reset_chat)

st.markdown("<div style='height: 20px;'></div>", unsafe_allow_html=True)

# Display chat history
for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])

# Accept user input
if prompt := st.chat_input("Ask a research question..."):
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    response = ""

    if is_api_up and st.session_state.access_token:
        # ---- API Mode: Submit async job and poll ----
        with st.spinner("Submitting research query..."):
            try:
                headers = {"Authorization": f"Bearer {st.session_state.access_token}"}

                # Submit job
                r = httpx.post(
                    f"{API_BASE_URL}/api/v1/research",
                    json={"query": prompt},
                    headers=headers,
                    timeout=10,
                )

                if r.status_code == 202:
                    job_id = r.json()["job_id"]
                    st.toast(f"Job submitted: {job_id[:8]}...")

                    # Poll for results
                    progress_bar = st.progress(0, text="Researching...")
                    poll_count = 0
                    max_polls = 120  # 2 minutes max

                    while poll_count < max_polls:
                        time.sleep(2)
                        poll_count += 1
                        progress_bar.progress(
                            min(poll_count / max_polls, 0.95), text=f"Researching... ({poll_count * 2}s)"
                        )

                        status_r = httpx.get(
                            f"{API_BASE_URL}/api/v1/research/{job_id}",
                            headers=headers,
                            timeout=10,
                        )

                        if status_r.status_code == 200:
                            job_data = status_r.json()
                            if job_data["status"] == "completed":
                                response = job_data.get("result", "No results")
                                progress_bar.progress(1.0, text="Complete!")
                                break
                            elif job_data["status"] == "failed":
                                response = f"❌ Research failed: {job_data.get('error', 'Unknown error')}"
                                break

                    if not response:
                        response = "⏱ Research timed out. Check the API for results."

                elif r.status_code == 429:
                    response = "⚠️ Rate limited. Please wait and try again."
                else:
                    response = f"❌ Error: {r.json().get('detail', 'Unknown error')}"

            except Exception as e:
                response = f"❌ API Error: {e}"

    elif not is_api_up:
        # ---- Direct Mode: Call agents directly ----
        with st.spinner("Researching... (direct mode, this may take a while)"):
            try:
                from agents import run_research

                response = run_research(prompt)
            except Exception as e:
                response = f"❌ Error: {e}"
    else:
        response = "🔐 Please login in the sidebar to submit research queries."

    with st.chat_message("assistant"):
        st.markdown(response)
    st.session_state.messages.append({"role": "assistant", "content": response})
