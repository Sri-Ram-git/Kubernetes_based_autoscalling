# KubePilot paper: ICCTM 2027 version

**Venue:** IEEE International Conference on Intelligent Computing, Communication Technology and Management (ICCTM 2027), 27–29 May 2027, BIMA Campus, Bangalore. IEEE Conference Record #72296. Submission via Microsoft CMT (cmt3.research.microsoft.com/ICCTM2027).
Dates as published on icctmgt.com (read 27 Nov 2026): last submission **30 Jan 2027**, notification 31 Mar 2027, camera-ready 10–20 May 2027.

## Why this conference
Of the 22 conferences in the list, ICCTM is the only one whose call for papers names the paper's field: Track 1, "Intelligent Computing", lists *Cloud computing*, *Cloud, Edge, and Fog Computing* and *Distributed systems*. The two runners-up fit less well:
- **ICCCA 2027:** its tracks show only broad categories, with no cloud or distributed-systems topic.
- **ICCET 2027:** its site mixes in content from older events and requires 8–10 pages.

The paper's 5 pages fall inside ICCTM's 5–6-page guideline. The venue is also in the authors' city.

## Files (originals in `../` are untouched)
| File | Use |
|---|---|
| `KubePilot_ICCTM2027_submission_anonymous.docx/.pdf` | **Upload this to CMT.** Double-blind: author block replaced by "Anonymous Author(s)", acknowledgment removed, copyright-footer placeholder removed, document metadata set to "Anonymous". |
| `KubePilot_ICCTM2027_camera_ready_final.docx/.pdf` | After acceptance: full author block, acknowledgment, and the first-page copyright-line placeholder for the notice IEEE/ICCTM will issue. |
| `KubePilot_ICCTM2027_camera_ready.docx` | Older build that was open in Word when the final was generated; it lacks the last two fixes (Fig. 1 label, reference alignment). Safe to delete. |

## ICCTM rules applied, and what could not be confirmed
- Applied: IEEE two-column conference template (linked from the ICCTM call for papers); double-blind review; 5–6 pages (the paper is 5); Word or PDF upload via CMT; no salutations in the author list.
- **Not confirmed:** ICCTM's guideline pages (`/paper-submission`, `/author-guidelines`, `/guidelines`) return 404. The linked "ICCTM-CFP.pdf" (>10 MB) could not be read and may be only a flyer. So paper size (kept as **A4**, as in your supplied template), margins and any ICCTM-specific template details are unconfirmed. Open that PDF yourself; if it requires US Letter, the template's Letter variant must be used.
- **Similarity and AI limit:** ICCTM states up to 30% similarity (excluding references, checked with Turnitin) and "AI content less than 20%". No Turnitin or AI-detector score was produced here. Local overlap measurement: 0.9% of body words in 8-word runs shared with your project report, and 0.9% with the earlier draft. That is not a Turnitin score, so run the university's Turnitin before uploading.

## Changes from the previous version
- **Fig. 2:** redrawn from the same verified means (repo `paired_comparison.csv`) with legible labels; the pair counts are now in the caption.
- **Fig. 1:** narrowed to 3.05 in, so Table I now fits on page 2 (the earlier column gap is gone); one overflowing label shortened.
- **Headings:** "VIII.CONCLUSION" spacing fixed.
- **Tables:** stray auto-lettered footnotes (a, b) removed.
- **References:** the three URL references are left-aligned, removing stretched gaps.
- **HPA description:** the paper now notes that the HPA's `behavior` field tunes stabilization and rates per direction, not per metric [1], so the motivation does not understate the HPA.
- **Wording:** the introduction's opening generalization was softened, and the paper now says explicitly that memory utilization is converted from the controller's limit-based value to a request basis for the analysis.
- No results, data, references or claims were added or removed.

## Still for you to confirm (see also `../SUBMISSION_CHECKLIST.md`)
1. Author names, order, affiliation and emails. Decide on supervisor co-authorship.
2. Paper size (A4 vs Letter) from the ICCTM-CFP.pdf or the organizers.
3. That the benchmark campaigns ran the PRAH build the paper describes.
4. Holm reference issue number ("no. 2").
5. The hedged sentence on why detection was faster (Section VI-B).
