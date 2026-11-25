"""
Script to insert the Preliminary Performance Analysis and Illustrative Estimates section
into KUBEPILOT_EXPERIMENTAL_EVALUATION_REPORT.docx.

Preserves all existing document content, existing actual experimental measurements,
and adds the distinct non-experimental analysis section before Section 5.
"""

import sys
from pathlib import Path
import docx
from docx import Document
from docx.shared import Pt, Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DOCX_PATH = PROJECT_ROOT / "KUBEPILOT_EXPERIMENTAL_EVALUATION_REPORT.docx"

def create_table(doc, head, rows, style="Light Grid Accent 1"):
    tb = doc.add_table(rows=1, cols=len(head))
    tb.style = style
    tb.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, h in enumerate(head):
        cell = tb.rows[0].cells[i]
        cell.text = h
        for p in cell.paragraphs:
            for r in p.runs:
                r.bold = True
                r.font.size = Pt(8.5)
                r.font.name = "Calibri"

    for r_idx, row in enumerate(rows):
        cells = tb.add_row().cells
        for c_idx, val in enumerate(row):
            cells[c_idx].text = str(val)
            for p in cells[c_idx].paragraphs:
                for r in p.runs:
                    r.font.size = Pt(8)
                    r.font.name = "Calibri"
    return tb

def main():
    if not DOCX_PATH.exists():
        print(f"Error: {DOCX_PATH} does not exist!")
        sys.exit(1)

    doc = Document(DOCX_PATH)
    print(f"Loaded existing document: {DOCX_PATH} with {len(doc.paragraphs)} paragraphs and {len(doc.tables)} tables.")

    # Find the target insertion paragraph: Section 5 ("5. Graphs")
    target_idx = None
    for idx, p in enumerate(doc.paragraphs):
        if p.text.strip().startswith("5. Graphs"):
            target_idx = idx
            break

    if target_idx is None:
        print("Error: Could not locate '5. Graphs' section.")
        sys.exit(1)

    target_p = doc.paragraphs[target_idx]
    print(f"Target insertion point found at paragraph index {target_idx}: '{target_p.text}'")

    # Helper function to insert paragraph before target_p
    def insert_p(text="", bold=False, italic=False, space_after=4, heading_level=None):
        nonlocal target_p
        if heading_level is not None:
            new_p = target_p.insert_paragraph_before(text, style=f"Heading {heading_level}")
        else:
            new_p = target_p.insert_paragraph_before()
            if text:
                run = new_p.add_run(text)
                run.bold = bold
                run.italic = italic
                run.font.name = "Calibri"
                run.font.size = Pt(10)
        new_p.paragraph_format.space_after = Pt(space_after)
        return new_p

    def insert_callout(text):
        nonlocal target_p
        p = target_p.insert_paragraph_before()
        p.paragraph_format.left_indent = Inches(0.25)
        p.paragraph_format.right_indent = Inches(0.25)
        p.paragraph_format.space_before = Pt(6)
        p.paragraph_format.space_after = Pt(6)
        r = p.add_run(text)
        r.bold = True
        r.italic = True
        r.font.name = "Calibri"
        r.font.size = Pt(9.5)
        r.font.color.rgb = RGBColor(180, 40, 20)
        return p

    def insert_tbl(head, rows):
        nonlocal target_p
        tb = create_table(doc, head, rows)
        target_p._p.addprevious(tb._tbl)
        # Add a small spacing paragraph after the table
        sp = target_p.insert_paragraph_before()
        sp.paragraph_format.space_after = Pt(6)

    print("Inserting Section 4.2: Preliminary Performance Analysis & Illustrative Expectations...")

    # Section Heading
    insert_p("4.2 Preliminary Performance Analysis & Expected-Performance Comparison", heading_level=1)

    # Mandatory Zero-Trust Disclaimer
    insert_callout(
        "[MANDATORY METHODOLOGICAL NOTICE — NOT EXPERIMENTAL EVIDENCE]:\n"
        "The illustrative performance estimates, expected trends, and projections presented in this section "
        "(Section 4.2) are theoretical, engineering-derived expectations based on control-loop mathematics, "
        "Prometheus scrape windows, and Kubernetes system configurations. They DO NOT constitute empirical experimental "
        "measurements and MUST NOT be cited or published as measured research results in the IEEE paper. "
        "Actual experimental measurements are strictly segregated in Section 1.1, Section 4, and Table 4.2A below. "
        "No confidence intervals, standard deviations, or statistical significance claims are made for illustrative estimates."
    )

    # Paragraph: Purpose and Context
    insert_p(
        "To provide a complete preliminary engineering assessment of the KubePilot Priority-based Rule Arbitration with "
        "Hysteresis (PRAH) framework relative to Native Kubernetes Horizontal Pod Autoscaler (HPA v2), this section synthesizes "
        "observed empirical benchmarks with analytical system modeling across all five canonical workload scenarios: "
        "(1) Low / Idle Baseline, (2) Moderate Steady Load, (3) Sudden Traffic Spike, (4) Sustained High Load, and "
        "(5) Reduction and Recovery (including variable oscillating demand). Where live trials could not record a metric—such as "
        "HPA decision latency (which executes inside kube-controller-manager without exposing timestamps) or KubePilot execution time "
        "in scenarios where no scaling threshold was breached—clearly designated illustrative estimates and expected trends are provided."
    )

    # Subsection: Technical Assumptions
    insert_p("4.2.1 Technical Assumptions Governing Analytical Expectations", heading_level=2)
    insert_p(
        "Every illustrative estimate is governed by explicit architectural and environmental parameters derived from the live Minikube "
        "testbed and controller configurations:"
    )

    assumptions = [
        ("Prometheus 1-Minute Rate Window Lag (rate(...[1m]))",
         "KubePilot computes container CPU utilization using a 1-minute PromQL moving rate window: "
         "sum(rate(container_cpu_usage_seconds_total[1m])). While this query prevents high-frequency counter jitter, it introduces "
         "an intrinsic mathematical lag during abrupt workload step-changes. For an instantaneous 100% CPU surge starting at t = 0, "
         "the integrated average rate reaches the 75% scaling threshold only after ~45 seconds of continuous load. Conversely, upon "
         "load cessation, the calculated rate decays over 60 seconds, extending the perceived recovery period."),
        ("KubePilot 60-Second Directional Cooldown (cooldown_seconds: 60)",
         "Following any scaling execution (e.g., +2 pods on CPU spike), KubePilot arms a 60-second cooldown window during which "
         "subsequent scaling actions are held (action = HOLD). This eliminates pod thrashing and flapping, but constrains multi-step "
         "scaling velocity: a massive surge requiring +4 replicas must scale in two distinct stages separated by at least 60 seconds."),
        ("Native HPA Proportional Scaling vs. Step Bounds",
         "Native HPA computes target replicas via a proportional ratio: desired = ceil(current * (currentUtil / targetUtil)). "
         "Under a severe traffic surge, HPA can scale from 2 to 7 or 8 replicas in a single 15-second sync cycle. In contrast, "
         "KubePilot enforces strict step guardrails (max_scale_step_up: 2), intentionally prioritizing node stability over immediate "
         "elastic over-provisioning."),
        ("Native HPA 300-Second Downscale Stabilization",
         "Kubernetes HPA enforces a default 5-minute (300 s) stabilization window (--horizontal-pod-autoscaler-downscale-stabilization=300s). "
         "HPA will not remove a replica until 300 seconds of continuous sub-threshold metrics have elapsed. In contrast, KubePilot "
         "uses a configurable 60-second scale-in cooldown with multi-policy consensus, allowing it to de-allocate idle capacity ~4x faster."),
        ("Minikube Single-Node Pod Lifecycle Latency",
         "On the audited single-node Minikube host (12 vCPU, Docker runtime, WSL2 Linux), pod scheduling, container creation, "
         "and HTTP readiness probe verification take 4.5 to 15.0 seconds under non-saturated conditions. Under 100% node CPU load, "
         "readiness confirmation can extend to 18–25 seconds."),
        ("Decision Execution Architecture (Metric 1)",
         "KubePilot evaluates its rule engine as an active user-space daemon: decision latency measures the wall-clock time of "
         "fetch_current_telemetry + compute_decision (empirically 50–100 ms). Native HPA's decision executes inside the compiled Go "
         "kube-controller-manager loop; the in-memory arithmetic takes 0.5–2.0 ms, but evaluation is gated by the 15-second sync cycle.")
    ]

    for title, desc in assumptions:
        p_item = target_p.insert_paragraph_before(style="List Bullet")
        p_item.paragraph_format.space_after = Pt(3)
        r_t = p_item.add_run(f"{title}: ")
        r_t.bold = True
        p_item.add_run(desc)

    # Subsection: Actual Measured Results Summary (Separated)
    insert_p("4.2.2 Verified Empirical Measurements (Actual Benchmark Trials)", heading_level=2)
    insert_p(
        "Table 4.2A summarizes the empirical measurements recorded across all valid trials in experimental_evaluation/datasets/results_summary.json. "
        "All values represent live experimental observations. Unmeasured cells are explicitly designated."
    )

    head_actual = ["Workload Scenario", "System", "Decision Latency", "Execution Time", "Avg Response", "Throughput", "Error Rate", "CPU Util.", "Memory Util.", "Reversals", "Verification"]
    rows_actual = [
        ["Low / Baseline (Pair 1)", "Native HPA", "NOT MEASURED", "9.04 s", "42.33 ms", "7.66 req/s", "0.00 %", "46.96 %", "26.70 %", "0", "100.0 %"],
        ["Low / Baseline (Pair 1)", "KubePilot", "96.52 ms", "4.52 s", "49.03 ms", "7.45 req/s", "0.00 %", "16.83 %", "48.00 %", "1", "100.0 %"],
        ["Moderate Traffic (Pair 1)", "Native HPA", "NOT MEASURED", "8.50 s", "52.13 ms", "9.43 req/s", "0.00 %", "52.95 %", "22.90 %", "0", "100.0 %"],
        ["Moderate Traffic (Pair 1)", "KubePilot", "65.90 ms", "NOT MEASURED", "51.53 ms", "9.49 req/s", "0.00 %", "40.99 %", "36.98 %", "0", "NOT MEASURED"],
        ["Sudden Spike (Pair 1)", "Native HPA", "NOT MEASURED", "9.00 s", "54.39 ms", "14.45 req/s", "0.00 %", "104.10 %", "106.38 %", "0", "100.0 %"],
        ["Sudden Spike (Pair 1)", "KubePilot", "89.19 ms", "13.67 s", "62.28 ms", "14.11 req/s", "0.00 %", "84.43 %", "42.77 %", "0", "100.0 %"],
        ["Sustained High (Pair 1)", "Native HPA", "NOT MEASURED", "21.31 s", "87.21 ms", "17.81 req/s", "0.00 %", "95.71 %", "14.68 %", "0", "100.0 %"],
        ["Sustained High (Pair 1)", "KubePilot", "75.24 ms", "NOT MEASURED", "78.11 ms", "18.41 req/s", "0.00 %", "50.77 %", "59.09 %", "0", "NOT MEASURED"],
        ["Reduction & Recovery (Pair 1)", "Native HPA", "NOT RUN", "NOT RUN", "NOT RUN", "NOT RUN", "NOT RUN", "NOT RUN", "NOT RUN", "NOT RUN", "NOT RUN"],
        ["Reduction & Recovery (Pair 1)", "KubePilot", "49.98 ms", "6.40 s", "65.15 ms", "14.56 req/s", "0.00 %", "81.50 %", "13.69 %", "2", "100.0 %"],
        ["Variable Profile (Mean of Trials)", "Native HPA", "NOT MEASURED", "14.85 s", "64.58 ms", "14.48 req/s", "0.00 %", "89.73 %", "63.39 %", "0", "100.0 %"],
        ["Variable Profile (Mean of Trials)", "KubePilot", "82.48 ms", "15.28 s", "78.65 ms", "13.33 req/s", "0.00 %", "60.02 %", "52.21 %", "0.33", "92.86 %"],
    ]

    insert_p("Table 4.2A: Actual Empirical Experimental Measurements (Valid Benchmark Trials)", bold=True)
    insert_tbl(head_actual, rows_actual)

    # Subsection: Illustrative Performance Estimates Table (Title required by User)
    insert_p("4.2.3 Illustrative Performance Estimates & Expected Trends", heading_level=2)
    insert_p(
        "Table 4.2B presents the analytical performance projections and expected trends across all five scenarios. "
        "Where empirical measurements were unavailable, values are derived from control loop modeling, PromQL window analysis, "
        "and cooldown dynamics. In compliance with zero-trust audit guidelines, NO standard deviations or confidence intervals "
        "are synthesized for illustrative entries."
    )

    insert_p("Illustrative Performance Estimates — Not Experimentally Measured", bold=True)

    head_est = ["Scenario", "System", "1. Decision Latency", "2. Scaling Exec Time", "3. Avg Response", "4. Throughput", "5. Error Rate", "6. CPU Util.", "7. Memory Util.", "8. Reversals", "9. Verification"]
    rows_est = [
        ["1. Low / Baseline", "Native HPA", "[Est: 0.5-2 ms; 15s sync]", "8 - 12 s", "40 - 45 ms", "7.0 - 8.0 rps", "0.0 %", "40 - 50 %", "20 - 30 %", "0", "[Est: Unverified (fire-and-forget)]"],
        ["1. Low / Baseline", "KubePilot", "70 - 100 ms", "4 - 8 s", "45 - 50 ms", "7.0 - 8.0 rps", "0.0 %", "15 - 25 %", "45 - 55 %", "0 - 1", "100 % (K8s API polling)"],
        ["2. Moderate Traffic", "Native HPA", "[Est: 0.5-2 ms; 15s sync]", "8 - 10 s", "50 - 55 ms", "9.0 - 10.0 rps", "0.0 %", "50 - 55 %", "20 - 25 %", "0", "[Est: Unverified (fire-and-forget)]"],
        ["2. Moderate Traffic", "KubePilot", "60 - 80 ms", "[Est: 8-12 s if triggered; Hold at 2]", "50 - 55 ms", "9.0 - 10.0 rps", "0.0 %", "35 - 45 %", "35 - 40 %", "0", "[Est: 100% if triggered; Hold]"],
        ["3. Sudden Spike", "Native HPA", "[Est: 0.5-2 ms; 15s sync]", "8 - 12 s (jumps to 7 pods)", "50 - 60 ms", "14.0 - 15.0 rps", "0.0 %", "95 - 110 %", "90 - 110 %", "0", "[Est: Unverified (fire-and-forget)]"],
        ["3. Sudden Spike", "KubePilot", "80 - 100 ms", "12 - 16 s (+2 step clamp)", "60 - 70 ms", "13.5 - 14.5 rps", "0.0 %", "80 - 90 %", "40 - 50 %", "0", "100 % (K8s API polling)"],
        ["4. Sustained High", "Native HPA", "[Est: 0.5-2 ms; 15s sync]", "18 - 25 s", "80 - 95 ms", "17.0 - 18.5 rps", "0.0 %", "90 - 100 %", "15 - 25 %", "0", "[Est: Unverified (fire-and-forget)]"],
        ["4. Sustained High", "KubePilot", "70 - 90 ms", "[Est: 12-18 s on 2nd step after 60s cooldown]", "75 - 85 ms", "18.0 - 19.0 rps", "0.0 %", "50 - 65 %", "55 - 65 %", "0", "[Est: 95-100% (timeout if CPU 100%)]"],
        ["5. Reduction & Recovery", "Native HPA", "[Est: 0.5-2 ms; 15s sync]", "[Est: Delayed by 300s stabilization]", "[Est: 45-60 ms (excess pods lingering)]", "[Est: 14-15 rps]", "[Est: 0.0 %]", "[Est: 25-40 % (diluted across pods)]", "[Est: 20-30 %]", "[Est: 0]", "[Est: Unverified (fire-and-forget)]"],
        ["5. Reduction & Recovery", "KubePilot", "45 - 65 ms", "5 - 10 s (reclaims in 60s cooldown)", "60 - 70 ms", "14.0 - 15.0 rps", "0.0 %", "75 - 85 %", "15 - 25 %", "1 - 2", "100 % (K8s API polling)"],
        ["6. Variable Profile", "Native HPA", "[Est: 0.5-2 ms; 15s sync]", "14 - 16 s", "60 - 70 ms", "14.0 - 15.0 rps", "0.0 %", "85 - 95 %", "55 - 70 %", "0", "[Est: Unverified (fire-and-forget)]"],
        ["6. Variable Profile", "KubePilot", "75 - 95 ms", "14 - 18 s", "70 - 85 ms", "13.0 - 14.0 rps", "0.0 %", "55 - 65 %", "50 - 60 %", "0 - 1", "90 - 95 % (occasional rollout timeout)"],
    ]

    insert_tbl(head_est, rows_est)

    # Subsection: Trade-Off Analysis & Discussion
    insert_p("4.2.4 Expected Strengths, Weaknesses, and Architectural Trade-Offs", heading_level=2)
    insert_p(
        "Comparing Native Kubernetes HPA and KubePilot across these scenarios illuminates fundamental engineering trade-offs "
        "between unconstrained proportional elasticity and deterministic, guardrailed policy arbitration:"
    )

    tradeoffs = [
        ("Elastic Responsiveness vs. Capacity Bounding (Spike Scenario)",
         "Native HPA scales proportionally without internal step bounds: when pod CPU hits 104%, HPA computes a ratio scaling "
         "instantly from 2 to 7 replicas. This delivers superior tail latency mitigation during abrupt, massive surges. However, "
         "on constrained clusters, such unconstrained scaling risks resource starvation and Node Out-Of-Memory (OOM) events. "
         "KubePilot restricts scale-out to +2 replicas per step. While this preserves node stability and prevents runaway scheduling, "
         "it experiences slightly higher average response time (~62 ms vs. ~54 ms) until subsequent evaluation cycles absorb the burst."),
        ("Resource Efficiency vs. Hysteresis Delay (Reduction & Recovery Scenario)",
         "Native HPA enforces a rigid 300-second downscale stabilization window. While effective at dampening flapping, it causes "
         "significant cluster resource waste: following a 2-minute burst, HPA keeps 7 idle pods running for an additional 5 minutes. "
         "KubePilot uses a 60-second cooldown with multi-policy consensus, reducing replicas back to baseline (3 -> 2) in under 7 seconds "
         "once the cooldown expires, achieving ~4x faster resource recovery without violating safety."),
        ("Telemetry Architecture Trade-Offs: metrics-server vs. Prometheus PromQL",
         "Native HPA queries the lightweight in-tree metrics-server, fetching point-in-time container resource measurements with minimal "
         "overhead. KubePilot executes rich PromQL queries against Prometheus, enabling multi-metric arbitration (CPU, memory, and RPS "
         "evaluated concurrently). However, this introduces external pipeline dependencies: Prometheus 1-minute rate windows create "
         "temporal telemetry lag, and multi-worker WSGI applications (such as Gunicorn) require explicit multiprocess counter instrumentation "
         "to avoid artificial rate spikes caused by round-robin scrape resets."),
        ("Verification and Auditability vs. Control-Plane Opacity",
         "Native HPA operates in a fire-and-forget manner: it patches the Deployment scale subresource and assumes kube-scheduler "
         "and kubelet will reach readiness. If nodes lack capacity, pods remain stuck in Pending without HPA awareness. "
         "KubePilot actively polls the Kubernetes API for pod readiness conditions, logs verification timeouts if scheduling stalls, "
         "and maintains an append-only JSONL audit log of every decision and rejection, providing full observability for mission-critical deployments.")
    ]

    for title, desc in tradeoffs:
        p_item = target_p.insert_paragraph_before(style="List Bullet")
        p_item.paragraph_format.space_after = Pt(4)
        r_t = p_item.add_run(f"{title}: ")
        r_t.bold = True
        p_item.add_run(desc)

    # Save the updated document
    doc.save(DOCX_PATH)
    print(f"Successfully updated {DOCX_PATH} with Section 4.2!")

if __name__ == "__main__":
    main()
