# KubePilot IEEE paper: verification notes and pre-submission checklist

Files: `KubePilot_IEEE_Conference_Paper.docx` (built on the supplied A4 IEEE conference template, styles untouched), `KubePilot_IEEE_Conference_Paper.pdf` (exported by Microsoft Word), `fig1_architecture.png`.
Length: 5 pages, about 3,750 words of body text plus 16 references.

## 1. Where the numbers come from

Every result in the paper was checked against the final design-project report **and** against the raw benchmark outputs in this repository:

- `experimental_evaluation/research_grade/r10/paired_comparison.csv`, `report_table_8_6.csv`, `integrity.json`
- `experimental_evaluation/research_grade/v2/paired_comparison.csv`, `report_table_8_6.csv`
- `experimental_evaluation/raw/v2_*_p1_HPA.json` (trial durations)

Figures 2 and 3 are the report's Fig. 9.2 and Fig. 9.5 unchanged. Fig. 1 is a single-column redraw of the report's Fig. 6.1 (same ten stages and feedback loop).

## 2. Discrepancies found between the report and the raw data

| Item | Report says | Raw data / source says | Paper uses |
|---|---|---|---|
| r10 efficiency difference, lower CI bound (Table 9.5) | −2.0 | −1.946 → **−1.9** | −1.9 |
| Trial length | "240-second trials" | 240 s, but **360 s** for reduction_recovery | both stated |
| Zhou & Yong reference [17 in report] | only "IEEE Xplore document no. 10772216" | vol. 12, pp. 189722–189734, doi:10.1109/ACCESS.2024.3509876 (Crossref) | full form |

You may want to correct the first and third items in the report as well.

## 3. Reference verification

All 16 references were checked on 27 Nov 2026:

- DOIs [4]–[13], [15]: metadata retrieved from Crossref (title, authors, venue, volume/issue, pages, year all match).
- [16] Holm 1979: vol. 6, pp. 65–70, 1979 confirmed via OpenAlex. **The issue number (no. 2) was not returned by any source**; it comes from your report. Confirm, or drop "no. 2".
- [15] Wilcoxon 1945: Crossref returns first page 80 only; the end page 83 comes from your report.
- [1]–[3], [14] (Kubernetes HPA, VPA, KEDA, Prometheus pages): URLs load (HTTP 200) with the cited titles. The HPA page confirms the replica formula, the largest-of-all-metrics rule and the 300 s default scale-down window, all of which the paper cites.
- Reference [8] in the report (Kubernetes "Overview") and the old draft's "Node Autoscaling" page are not cited, because the paper does not need them.

## 4. Similarity and AI-detection checks: what was and was not done

- **No plagiarism checker (Turnitin, iThenticate, etc.) and no AI detector was available in this environment, so no similarity or AI score exists.** No percentages are claimed.
- The paper text was **not** uploaded to any online checker, because that would send your unpublished paper to a third party. Run your university's licensed Turnitin/iThenticate yourself.
- **Local overlap measurement (not a Turnitin score):** the share of paper words, excluding references, that sit inside word sequences also found in each source:

  | Compared with | 8-word sequences | 5-word sequences |
  |---|---|---|
  | Final design-project report | 0.9% | 11.1% |
  | Earlier IEEE paper draft | 1.0% (mostly the author block) | 5.4% |

  The remaining matches are numbers and technical terms (e.g. "at 51 s from two to four replicas"). This matters because your report will probably be in the university's Turnitin repository, and Turnitin flags overlap with it even though it is your own work. Turnitin also searches the web and journals, which this measurement cannot do.
- AI-style risk: the text was written from scratch rather than paraphrased, with varied sentence lengths (mean 18 words, SD 10). It was also scanned for stock phrasing ("leverage", "robust", "seamless", "furthermore", "delve" etc.), and none was found. No detector score can be predicted or guaranteed.

## 5. Items that need your confirmation before submission

1. **Authors**: names, order, affiliation line ("Dept. of Computer Science and Engineering, Alliance University, Bengaluru") and email addresses were taken from the earlier draft. Confirm them, and decide whether your supervisor, Dr. Iwin Thanakumar Joseph, should be a co-author. At present the supervisor is only thanked in the Acknowledgment.
2. **Copyright footer** on page 1 still shows the template placeholder `XXX-X-XXXX-XXXX-X/XX/$XX.00 ©20XX IEEE`. Replace it with the line your conference supplies, or delete it if the call for papers says so.
3. **Target venue rules**: page limit, whether review is double-blind (if so, remove names and the acknowledgment), and whether A4 or US Letter is required. The supplied template is A4.
4. **Which build ran the benchmarks.** The report notes that the cluster ran an older image than the archived source. The paper describes the current source (for example, the bearer-token requirement and the reversal-only, relative 5% band). Confirm that the v2/r10 campaigns used a build with this PRAH behaviour.
5. **Interpretive sentence (Section VI-B):** "The design offers plausible reasons, such as the 10 s loop and a critical rule that adds two replicas with no persistence delay, but we did not isolate their individual effects." The report does not say *why* detection was earlier; this sentence is a hedged reading of the configuration. Keep it or delete it.
6. **Simulated demonstrations (Section VI-A)** come from the report's "documented demonstration" (Table 9.2 and Section 9.6). Confirm you have the evidence (screenshots or logs) if a reviewer asks.
7. **Accessed dates** for the web references are set to Nov. 27, 2026, the date they were checked.
8. **Heading "VIII.CONCLUSION"**: the template's automatic numbering leaves almost no gap after "VIII." in Word's PDF export. If your conference's format checker objects, adjust the Heading 1 tab stop in Word.
9. **Prior publication**: Figs. 2 and 3 also appear in the project report. A student report is not normally counted as prior publication, but check the venue's policy.

## 6. Scope notes (deliberately left out)

- No ML or forecasting is described as part of KubePilot. Prediction is mentioned only as related work [13].
- The historical exploratory runs of 24 Oct 2026 and the incomplete r9 campaign are excluded, as in the report.
- Dashboard screenshots, the REST endpoint list and the source listings are omitted to keep the paper research-focused.
