import pandas as pd
import streamlit as st

from ui.models import MetricPoint


def line_chart(
    series: dict[str, list[MetricPoint]],
    keys: list[str],
    labels: dict[str, str],
    *,
    y_label: str,
) -> None:
    records = [
        {"timestamp": point.timestamp, "metric": labels.get(key, key), "value": point.value}
        for key in keys
        for point in series.get(key, [])
    ]
    if not records:
        st.info("No samples are available for this time window.")
        return
    frame = pd.DataFrame(records).pivot_table(
        index="timestamp",
        columns="metric",
        values="value",
        aggfunc="sum",
    )
    st.line_chart(frame, y_label=y_label, height=240)
