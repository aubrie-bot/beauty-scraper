import html
import time

import pandas as pd
import streamlit as st

from utils import DEFAULT_BRANDS, parse_brand_input, run_analysis, sanitize_text

st.set_page_config(
    page_title="North America Beauty Brand Trend Ranking - Google Trends Edition",
    page_icon="💄",
    layout="wide",
)

CACHE_TTL_SECONDS = 1800
SESSION_RATE_LIMIT_SECONDS = 90

st.markdown("""
<style>
.hero {
    padding: 1.2rem 1.4rem;
    border-radius: 20px;
    background: linear-gradient(135deg, #ffedf4 0%, #f7ecff 100%);
    border: 1px solid rgba(233, 30, 99, 0.12);
    margin-bottom: 1rem;
}
.card {
    background: #ffffff;
    border: 1px solid #f1d8e4;
    border-radius: 18px;
    padding: 16px 18px;
    margin-bottom: 12px;
}
.rank {
    font-size: 1.15rem;
    font-weight: 800;
    color: #d81b60;
}
.subtle {
    color: #7a6a72;
    font-size: 0.9rem;
}
.tiny {
    color: #8d7b84;
    font-size: 0.8rem;
}
</style>
""", unsafe_allow_html=True)


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def cached_run_analysis(geo, categories, use_monitor_fallback, use_default_brands, custom_brands):
    return run_analysis(
        geo=geo,
        categories=list(categories),
        use_monitor_fallback=use_monitor_fallback,
        use_default_brands=use_default_brands,
        custom_brands=list(custom_brands),
    )


def check_rate_limit():
    now = time.time()
    last_run = st.session_state.get("last_run_ts", 0)
    if now - last_run < SESSION_RATE_LIMIT_SECONDS:
        remain = int(SESSION_RATE_LIMIT_SECONDS - (now - last_run))
        st.warning(f"Please wait before trying again. You can re-run the analysis in about {remain} seconds.")
        return False
    st.session_state["last_run_ts"] = now
    return True


def clear_all_state():
    st.cache_data.clear()
    for key in list(st.session_state.keys()):
        del st.session_state[key]


st.markdown("""
<div class="hero">
    <h1>💄 North America Beauty Brand Trend Ranking</h1>
    <p>Ranks only verified, existing brands by combining Google Trends Trending Now with a curated pool of popular Sephora / Ulta brands for trend monitoring.</p>
</div>
""", unsafe_allow_html=True)

with st.sidebar:
    st.header("Analysis Settings")

    geo = st.selectbox("Region", ["US", "CA"], index=0)

    category_label = st.radio(
        "Category Scope",
        ["Makeup Only", "Skincare Only", "Makeup + Skincare"],
        index=0,
    )

    if category_label == "Makeup Only":
        categories = ["makeup"]
    elif category_label == "Skincare Only":
        categories = ["skincare"]
    else:
        categories = ["makeup", "skincare"]

    use_default_brands = st.toggle(
        "Use default Sephora / Ulta brand pool",
        value=True,
    )

    custom_brand_text = st.text_area(
        "Custom Brand List (one per line or comma-separated)",
        value="Rhode\nSaie\nMerit\nHaus Labs",
        height=180,
    )

    custom_brands = parse_brand_input(custom_brand_text)

    use_monitor_fallback = st.toggle(
        "Use brand monitoring keyword library when live trends are insufficient",
        value=True,
    )

    st.caption(f"Custom brands: {len(custom_brands)}")
    st.caption(f"Built-in reference brands: {len(DEFAULT_BRANDS)}")

    if st.button("♻️ Clear Cache & State", width="stretch"):
        clear_all_state()
        st.success("Cache and session state cleared.")

run_clicked = st.button("🔍 Start Analysis", type="primary", width="stretch")

if run_clicked and check_rate_limit():
    with st.spinner("Fetching Google Trends data and analyzing brands..."):
        result = cached_run_analysis(
            geo,
            tuple(categories),
            use_monitor_fallback,
            use_default_brands,
            tuple(custom_brands),
        )
        st.session_state["result"] = result

if "result" in st.session_state:
    result = st.session_state.get("result", {})
    aggregated = result.get("aggregated", [])
    live_terms_count = result.get("live_terms_count", 0)
    matched_live_count = result.get("matched_live_count", 0)
    fallback_used = result.get("fallback_used", False)
    progress_logs = result.get("progress_logs", [])
    raw_live_terms = result.get("raw_live_terms", [])
    brand_pool = result.get("brand_pool", [])

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Raw Live Trend Terms", live_terms_count)
    c2.metric("Matched Brand Terms", matched_live_count)
    c3.metric("Fallback", "Enabled" if fallback_used else "Not Used")
    c4.metric("Brand Pool Size", len(brand_pool))

    with st.expander("Current Brand Pool", expanded=False):
        if brand_pool:
            st.write(", ".join(brand_pool))
        else:
            st.write("No brands in pool.")

    with st.expander("Fetch Logs", expanded=False):
        for line in progress_logs:
            st.write(sanitize_text(line, 300))

    with st.expander("Raw Google Trends Terms", expanded=False):
        if raw_live_terms:
            for term in raw_live_terms:
                st.write(f"- {sanitize_text(term, 120)}")
        else:
            st.write("No raw trending terms captured.")

    st.subheader("🏆 Brand Ranking")

    if not aggregated:
        st.warning("No matching brand results found. Try adding custom brands, switching to Makeup + Skincare, or enabling fallback.")

    for idx, item in enumerate(aggregated, start=1):
        brand = sanitize_text(item.get("brand", ""), 100)
        mention_count = item.get("mention_count", 0)
        total_score = item.get("total_score", 0)
        sources = ", ".join(item.get("sources", []))

        st.markdown(f"""
        <div class="card">
            <div class="rank">#{idx} {html.escape(brand)}</div>
            <div class="subtle">
                Mentions: {mention_count} | Trend Score: {total_score}
            </div>
            <div class="tiny">Sources: {html.escape(sources)}</div>
        </div>
        """, unsafe_allow_html=True)

        with st.expander("View Top Trending Terms", expanded=False):
            top_items = item.get("top_items", [])
            if not top_items:
                st.write("No representative trending terms.")
            else:
                for t in top_items:
                    keyword = sanitize_text(t.get("keyword", ""), 140)
                    source = sanitize_text(t.get("source", ""), 40)
                    trend_score = t.get("trend_score", 0)
                    st.write(f"**{keyword}**  \nSource: {source} | Score: {trend_score}")

    st.subheader("📊 Raw Statistics Table")
    df = pd.DataFrame([
        {
            "Rank": i + 1,
            "Brand": sanitize_text(p.get("brand", ""), 100),
            "Mentions": p.get("mention_count", 0),
            "Trend Score": p.get("total_score", 0),
            "Sources": ", ".join(p.get("sources", [])),
        }
        for i, p in enumerate(aggregated)
    ])
    st.dataframe(df, width="stretch", hide_index=True)
else:
    st.info("Configure your settings in the sidebar, then click 'Start Analysis'.")
