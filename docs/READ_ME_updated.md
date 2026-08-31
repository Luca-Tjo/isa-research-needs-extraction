# Deep-Sea Research Mapping — Coding Matrix README

**Rewritten:** 31 August 2026 · **Maintained by:** Luca Tjossem
**Project:** Mapping the Global Deep-Sea Research Agenda

> This replaces the previous README, which had drifted from the workbook. A list of
> exactly what changed, and why, is at the end under **What changed and why**.
> Read that section first if you want to check my reasoning rather than the system.

---

## 1. Purpose of this workbook

This workbook codes raw source material for Task 1 and Task 2: it records what the
deep-sea literature and the ISA's own documents say about **research needs** — where
the science is insufficient, absent, or explicitly called for — and separately what
those sources say about **how those needs should be met**.

### A note on wording

The columns `Gap ID` and `Gap Type` keep their names, because renaming them would
break every formula and paste routine in this workbook.

Everywhere else, the working term is **research need** or **future research
priority**, not "knowledge gap". This is a constraint on what we *write*, not on what
we *read*: source documents use "knowledge gap", "key knowledge gaps", "data gap" and
"key data gaps" freely, those passages are exactly what we are looking for, and
passages using that language are flagged in `Notes`.

---

## 2. Tab guide

| Tab | Purpose | When to use |
|---|---|---|
| **Task 1 Document Log** | One row per source document. Tracks what has been collected, skimmed or coded. | Update immediately when a new document is added to SharePoint. |
| **Task 1 Coding Matrix** | One row per research need extracted from a document or interview. | The main output. |
| **Addressing Research Needs** | One row per passage stating *how* a research need should be met. Identical columns. | Where a source proposes a programme, method, collaboration, funding route, data infrastructure or institutional action. |
| **Other Info** | One row per passage that is not a research need, but is worth keeping for the report. | Reference material, definitions, criteria, and anything that helps interpret the evidence base. See §5b. |
| **Lists** | Dropdown source lists driving data validation. | Edit only when the framework itself changes — see §9. |

**The three output tabs answer three different questions**, and every extracted passage
goes to exactly one of them:

| Tab | The question it answers |
|---|---|
| Task 1 Coding Matrix | *What research is missing?* |
| Addressing Research Needs | *How should that research be done?* |
| Other Info | *What else in this document do I need for the report?* |

---

## 3. MSR Strategic Priorities

| # | Strategic Priority | Short name |
|---|---|---|
| 1 | Advancing scientific knowledge and understanding of deep-sea ecosystems, including biodiversity and ecosystem functions, in the Area. | Ecosystem function and biodiversity |
| 2 | Standardizing and innovating methodologies for deep-sea biodiversity assessment, including taxonomic identification and description, in the Area. | Methods of biodiversity assessment |
| 3 | Facilitating technology development for activities in the Area, including ocean observation and monitoring. | Technological development |
| 4 | Enhancing scientific knowledge and understanding of potential impacts of activities in the Area | Impacts of activities in the Area |
| 5 | Promoting dissemination, exchange and sharing of scientific data and deep-sea research outputs and increasing deep-sea literacy | Sharing of research and outputs |
| 6 | Strengthening deep-sea scientific capacity of ISA Members, in particular developing States | Capacity building of developing States |
| 7 | Understanding the social and economic challenges and impacts of deep-seabed resulting from externalities relating to deep-seabed mining. | Socioeconomic impacts of mining |
| 8 | The regulatory and management outputs that need to be produced to inform monitoring after implementation | Implementation and management methodology |

> **Important, and easy to miss.** The `MSR Strategic Priority` cells do **not** contain
> the sentences above. They contain an underscored token, e.g.
> `_1._Advancing_scientific_knowledge_and_understanding_of_deep_sea_ecosystems__including_biodiversity_and_ecosystem_functions__in_the_Area.`
> The `Subcategory` dropdown is an `INDIRECT` that resolves against that exact string.
> Paste a readable sentence into this column and the Subcategory dropdown stops working.
> Hyphens become underscores under Excel's defined-name rules; this is not a typo and
> must not be "corrected".

---

## 4. Column definitions — Task 1 Document Log

| Column | Definition |
|---|---|
| Document ID | Four digits, project-wide, never reused. `0001`–`0133` in use; `0051`, `0068` and `0121` are absent. |
| Name | Filename as it appears on SharePoint. A `_Conf` suffix marks the document confidential — see §8. |
| Full Title | Exact title from the cover or header. |
| Document ISA Code | e.g. `ISBA/26/LTC/2`, or `None`. |
| Date Published | Publication date. |
| Document Type | Regulatory Text · REMP Document · Workshop Report · Deliberative/Session Document · Implementation Evidence · Technical Study · Academic/Scientific Literature · Institutional/Advocacy Context · Economic/Valuation Studies · Interview |
| Internal or External? | Whether it is an ISA document. |
| Geographic Area Covered | CCZ · Northern Mid-Atlantic Ridge · Northwest Pacific · Indian Ocean · Global · or a combination. |
| Notes | Access problems, confidentiality flags, ambiguous scope. |
| Coded? | Not started · Skimmed · Coded. |
| Number of Gaps Stated | Count of rows this document produced. |

---

## 5. Column definitions — Coding Matrix *and* Addressing Research Needs

Both tabs use these fifteen columns, in this order.

| Col | Column | Definition |
|---|---|---|
| A | **Gap ID** | Sequential, never reused. Column A is pre-numbered — you do not type this. |
| B | **Source Document ID** | The four-digit Document ID this row came from. **This is the only key you type**; C, D, M and N look themselves up from it. |
| C | *Full Title* | **Formula** — `XLOOKUP` against the Document Log. Do not type. |
| D | *Source Type* | **Formula** — `XLOOKUP` against the Document Log. Do not type. |
| E | **MSR Strategic Priority** | The underscored token (§3). Blank for uncoded report material. |
| F | **Subcategory** | For priority 1 this is `Biotic` or `Abiotic`. For priorities 2–8 it is the named item itself. See §9. |
| G | **Specific Research Need** | **Priority 1 only** — the named item under Biotic or Abiotic. Blank for priorities 2–8. |
| H | **Verbatim Text** | The exact words of the source. Never paraphrased, never truncated mid-sentence. |
| I | **Geographic Area** | Where the need exists, as a controlled value. See §10. |
| J | **Scale** | Where the need exists, as specifically as the text supports. See §10. |
| K | **Mineral Type** | See §10. |
| L | **Gap Type** | `Explicit` or `Implicit`. See §6. |
| M | *Internal or External* | **Formula** — `XLOOKUP` against the Document Log. Do not type. |
| N | *Date of Source* | **Formula** — `XLOOKUP` against the Document Log. Do not type. |
| O | **Notes** | See §7. |

Page numbers are tracked outside this workbook so a passage can be traced back to its
source; they are deliberately not a column here.

---

## 5b. Column definitions — Other Info

This tab has a deliberately simple schema. Only two columns exist in the workbook:

| Col | Column | Definition |
|---|---|---|
| A | **Important passages to keep note of** | The passage, verbatim. |
| B | **DOC ID** | The four-digit Document ID it came from. |

> Existing rows use the unpadded form (`32` rather than `0032`). New rows are written
> four-digit for consistency with every other tab.

The extraction tool shows two further columns **on screen only** — the page number, and
a one-line note on why the passage was kept — so a passage can be triaged and traced
without opening the PDF. Copying to Excel emits **only columns A and B**, so the paste
matches the tab as it stands. Nothing needs to change in your workbook.

---

## 6. Key definitions

**Explicit research need** — the source states it directly: "data are insufficient",
"remains unknown", "further research is needed".

**Implicit research need** — the source signals it through proxy or indirect language
without naming it. A habitat described as "underrepresented"; a result based on
"limited data"; a recommendation to "ground truth" a model. *The LTC may flag
underrepresentation without ever using the word gap.* Implicit needs are the harder
and more valuable half of this exercise.

**Addressing a research need** — a passage stating *how* a need should be met: a
proposed programme, method, collaboration, funding route, data infrastructure or
institutional action. These go to the **Addressing Research Needs** tab, not the
Coding Matrix.

**Other info** — a passage that describes no research need and no means of addressing
one, but is worth keeping anyway. Two kinds qualify:

- **Reference material for the report** — definitions, agreed criteria, the wording of
  a standard. The Evora selection criteria for unique or rare areas are the model case.
- **Material that helps interpret the evidence base** — how findings differ across
  space or time, caveats about comparability, framing.

Both go to the **Other Info** tab. Nothing is written to the Coding Matrix with blank
coding columns: if it is not codeable against the framework, it is not a Coding Matrix
row. This keeps the Coding Matrix purely coded, and gives everything else one home
rather than two.

---

## 7. The Notes field

Notes carries the reasoning, and it is the field that repays the most effort. In
order of precedence:

1. If the passage sits under a heading the document itself designates as key or
   priority research needs, knowledge gaps or data gaps, **begin with `KEY —`**
   followed by the exact section heading. These carry more weight downstream.
2. If the passage is about making data from different sources comparable or
   shareable, **begin with `Data standardisation case —`**. There is no subcategory
   for this; the marker is what makes them findable as a group later. See §9, P5.
3. If the passage is ambiguous between categories, state the chosen category, the
   alternative, and why.
4. If it falls outside the framework entirely but was coded anyway, say so and explain.
   If it is not codeable at all, it belongs in **Other Info**, not here.
5. Otherwise, one plain line on what the research need actually is.

Machine-added flags append at the **end**, in square brackets, so they never displace
`KEY —` at the front:

- `[UNRECOGNISED LABEL: <value>]` — a Subcategory or Specific Research Need that is
  not an exact framework label. The row is still written; find these and fix them.
- `[VERBATIM UNVERIFIED]` — the quoted text could not be found in the source page.
  Treat the quote as suspect and check it against the PDF.
- `[AEPIs corrected to APEIs]` — see §10.

---

## 8. Confidential documents

26 of the 133 logged documents carry `_Conf` in the filename. These are processed
**only** on the local model running on the laptop; the cloud providers are
unavailable for them. Nothing from a `_Conf` document leaves the machine.

Note separately that Google's **free** Gemini tier uses submitted content to improve
Google's products, and must not be used for ISA material at all. The paid tiers of
both Gemini and Claude do not train on submitted data.

---

## 9. The coding framework

Subcategory and Specific Research Need labels must be reproduced **exactly** as
written here — they are matched against existing coded rows.

Every label below now exists in the workbook's `Lists` tab, so any row the tool
produces will pass Excel's data validation.

> **The framework is deliberately closed.** Adding a category part-way through means
> earlier rows were coded without it, and the analysis then has to treat "not in this
> category" and "coded before the category existed" as the same thing. If a genuinely
> missing category turns up, leave the row uncoded with an explanation in Notes and
> decide at the end — coding can always be re-run once, cheaply, over passages that
> are already stored.

### Priority 1 — Ecosystem function and biodiversity
*The deep-sea system as it exists. Baseline science, independent of mining.*

**Subcategory: `Biotic`** — the living environment.

| Specific Research Need | Meaning |
|---|---|
| `Life Histories` | Significant events and milestones for an organism from birth through development. |
| `Evolutionary history` | How species adapt, diverge and evolve through time. |
| `Connectivity` | Movement and dispersal of energy, biomass, nutrients and organisms between habitats — horizontal population dispersal and vertical benthic-pelagic linkages. |
| `Species taxonomy` | Discovering, describing and classifying deep-ocean organisms. |
| `Ecosystems functions` | Processes sustaining an ecosystem: nutrient cycling, habitat provision, trophic relationships. |
| `Microbial ecology` | Microbial communities and their role in the benthic ecosystem. |
| `Key indicator species` | Species whose presence, absence or condition indicates ecosystem condition. |
| `Biodiversity` | Variety of life at genetic, species and community level — richness, abundance, composition. Use where the need concerns *what life is present*. Where it concerns *what that life does*, use `Ecosystems functions`. |
| `Genetics and DNA` | Genetic diversity within and between populations, where the focus is the genetic material itself. For dispersal use `Connectivity`; for classification use `Species taxonomy`; for method use priority 2. |
| `Pelagic ecosystems` | The water-column system as it exists. *(Present in the Lists tab and in coded data, absent from the original brief.)* |

**Subcategory: `Abiotic`** — the non-living, physical or chemical environment.

| Specific Research Need | Meaning |
|---|---|
| `Bathymetry` | Benthic topography. |
| `Seabed and sediment properties` | Geological, chemical and physical properties of seabed and sediment. |
| `Oceanographic and hydrodynamic setting` | Physical ocean processes in benthic conditions. |
| `Natural disturbance regimes` | Frequency, intensity and extent of natural events that disrupt benthic ecosystems. |

### Priority 2 — Methods of biodiversity assessment
*Methodologies for biodiversity assessment only. Column G stays blank from here on.*

`Genetic and eDNA methods` · `Morphological Taxonomic` · `Image analysis` ·
`Reference collections and sample archiving methodology` ·
`Sampling and survey design methods` · `AI modelling`

### Priority 3 — Technological development

`Ocean observation, communication and monitoring` · `Autonomy, automation and robotics` ·
`Resource estimation and subsurface characterization technology` ·
`Machine learning and artificial intelligence` · `Mining and metal processing` ·
`Cross-sectoral collaboration between land and ocean mining`

### Priority 4 — Impacts of activities in the Area
*Pressures acting on the system — from mining and from other sources.*

`Removal of resources` · `Behaviour of plumes` · `Contaminant release and toxicity` ·
`Carbon cycle interactions` · `Noise and vibration` · `Light` ·
`How ecosystems respond to disturbance` · `DSM impact on pelagic ecosystems` ·
`Transboundary impacts` · `Cumulative impacts` ·
`Climate change and deep-sea ecosystems` · `Other pollution`

### Priority 5 — Sharing of research and outputs

`Deep-sea literacy` · `Underwater cultural heritage` · `Public and private partnerships` ·
`Enhancing transparency of data and research`

> **`Data standardisation` was proposed as a fifth label here and deliberately not
> adopted.** 158 rows have already been coded without it, and a category that exists for
> some rows and not others makes the analysis harder than having no category at all.
>
> Passages about common formats, vocabularies and intercalibration are coded to
> `Enhancing transparency of data and research`, with Notes beginning
> `Data standardisation case —` so they can be found together. If the category is ever
> wanted, re-running the classification stage splits them out — no PDFs need re-reading.
>
> Where the passage is about how data are *collected* rather than how they are
> *structured and shared*, it is priority 2 `Sampling and survey design methods`.

### Priority 6 — Capacity building of developing States

`Training programs` · `Technology transfer` · `Women's empowerment` ·
`Promoting international cooperation of relevant stakeholders` · `Capacity building`

> `Capacity building` is the catch-all — laboratory facilities, national research
> infrastructure, vessel access, funding. Use only where the passage does not specify
> one of the four mechanisms above it.

### Priority 7 — Socioeconomic impacts of mining

`Future mineral demand` · `Revenue sharing` · `Mining financial viability` ·
`Socioeconomic impacts` · `Non-market and existence values` · `Lifecycle assessment`

### Priority 8 — Implementation and management methodology

`Compliance and monitoring` · `APEIs effectiveness and management` ·
`Environmental thresholds and limits`

> **`APEIs effectiveness` and `APEIs management` were merged into one label**, and
> `Environmental thresholds and limits` was added, on 31 August 2026.
>
> Seven rows coded earlier still use the two separate labels — four `APEIs
> effectiveness` and three `APEIs management`. Until those are updated by hand, the
> older rows and the new ones will not group together in analysis. The tool always
> writes the merged label, and recognises the two old ones on the way in so they are
> corrected rather than flagged as unrecognised.

> `Environmental thresholds and limits` — threshold values, environmental quality
> standards, limits, reference points, and the operational definition of serious harm.
> `APEIs management` — how protected zones are managed once mining begins.
> `APEIs effectiveness` — whether the network is representative, well sited and adequate.

---

## 10. Boundary rules

These are the calls that get made wrongly most often.

| Boundary | Rule |
|---|---|
| **P1 vs P4** | P1 is the system as it exists; P4 is pressure acting on it. *"More baseline surveys of benthic biodiversity are needed"* → **P1**. *"How sediment plumes affect benthic biodiversity is unknown"* → **P4**. |
| **P4 vs P8** | P4 is the underlying science; P8 is the regulatory output that science must produce. *"More information on noise impacts on fauna is needed"* → **P4**. *"Minimum noise threshold values need to be established"* → **P8**. |
| **P2 vs P3** | P2 is methodology for **biodiversity assessment only**. Any technology or method for a non-biodiversity purpose → **P3**. |
| **Climate change** | Effects of climate change on deep-sea ecosystems → **P4 `Climate change and deep-sea ecosystems`**. Climate change as one stressor combining with mining → **P4 `Cumulative impacts`**. |
| **AI — three ways** | Identifying species or analysing biodiversity data → **P2 `AI modelling`**. Estimating resource abundance or characterising the subsurface → **P3 `Resource estimation and subsurface characterization technology`**. Everything else → **P3 `Machine learning and artificial intelligence`**. |
| **Data standardisation** | Not a category. Common formats, vocabularies and intercalibration → **P5 `Enhancing transparency of data and research`**, Notes beginning `Data standardisation case —`. How data are *collected* → **P2 `Sampling and survey design methods`**. |
| **P4 vs P7 on lifecycle** | Environmental impacts occurring *in the Area* → **P4**. Comparative accounting across the full production chain, weighing deep-seabed against terrestrial sources → **P7 `Lifecycle assessment`**. |

### Controlled vocabularies

**Geographic Area** (column I) — the coarse bucket:
`CCZ` · `Northern Mid-Atlantic Ridge` · `Northwest Pacific` · `Indian Ocean` ·
`Global` · `Unspecified`

> `NMAR`, `North MAR`, `Northern MAR` and `Mid-Atlantic Ridge` all appear in the
> workbook. They are all written out in full as `Northern Mid-Atlantic Ridge` on the
> way in.

**Scale** (column J) — the *finest* location the text supports, written freely:
"APEIs in the CCZ", "western and central CCZ", "contract areas adjacent to APEIs 1, 4
and 7". Use `Regional` or `Global` only where the text supports nothing narrower.

> **Always write `APEIs`, never `AEPIs`.** The transposed spelling appears seven times
> in existing rows and is corrected automatically on write.

**Mineral Type** (column K):
`Polymetallic Nodules` · `Polymetallic Sulphides` · `Cobalt-rich Ferromanganese Crusts` ·
`All` · `Unspecified`

> This column is empty in all 158 existing Coding Matrix rows, and the one row that
> uses it on the other tab says `Polymetallic Sulphide Deposits`. The list above is the
> going-forward standard; older rows are inconsistent with it and are left alone.
> `Ferromanganese Crusts`, `Cobalt-rich crusts` and `Polymetallic Sulphide Deposits`
> are all recognised on the way in and rewritten to the standard above.

---

## 11. Coding rules

1. **One row per distinct research need**, not per sentence and not per document. Two
   sentences in one paragraph describing the same need are coded once; adjacent
   sentences describing different needs are coded separately.
2. **Verbatim text before interpretation.** Fill column H before deciding the coding.
3. **Do not force a need into a priority.** Where a passage genuinely *is* a research
   need but fits no priority, leave E, F and G blank and explain in Notes. A recurring
   blank may mean the framework is missing a category — that is a finding, not an
   error. This is the only case that produces a blank-priority Coding Matrix row;
   a passage that is not a research need at all goes to **Other Info** instead.
4. **A passage making substantively distinct claims about more than one category gets
   one row per category**, repeating the verbatim text. Do not merge categories into a
   single row.
5. **Colleague and LTC interview input is a primary source**, not a verification layer.
   Code what a colleague says is missing even if no document states it.
6. **Interview notes covering both Task 1 and Task 2 are coded as separate rows**
   tagged to the relevant content, even from one conversation.
7. **IDs are never reused**, even where a row is deleted. Mark deletions in Notes.
8. **Nothing to extract is a valid result.** Participant lists, agendas, reference
   lists, figure captions and raw data tables should produce no rows.

---

## 12. ID conventions

| Type | Format | Example |
|---|---|---|
| Document | `####` | `0007` |
| Document filename | `DOC-####_Type_Name_YYYY-MM-DD` | `DOC-0007_DOC_Deep CCZ Biodiversity Synthesis Workshop_04-11-2019` |
| Confidential filename | as above, suffixed `_Conf` | `DOC-0008_DOC_EIS Global Sea Mineral Resources_01-04-2018_Conf` |

---

## What changed and why

Everything below was found by reading the workbook's actual contents rather than its
previous README. Check these — they are the assumptions the extraction tool is built on.

| # | Previous README said | The workbook actually does | Resolution |
|---|---|---|---|
| 1 | Column J is `Scope` — "contractor level or regional level" | Header is **`Scale`**, holding values like `Western CCZ and APEIs 2, 5, 8 and 9` | `Scale`, defined as the finest supportable location |
| 2 | `Specific Research Need` is "your own plain-language paraphrase" | Holds exact framework labels, and **only for priority 1** | Column G is a priority-1 framework label; paraphrase belongs in Notes |
| 3 | Gap IDs are `GAP-0001` | Column A holds plain integers, pre-numbered | Plain sequential integers; you do not type them |
| 4 | No mention of an Addressing Research Needs tab | The tab exists, with 6 coded rows from document `0032` | Documented in §2 and §6 |
| 5 | Columns C, D, M, N implied to be typed | All four are `XLOOKUP` formulas driven by column B | Marked as formulas in §5 |
| 6 | Priority is the readable sentence | Cells hold an underscored token; the Subcategory dropdown depends on it | Warning added to §3 |
| 7 | Framework listed 4 items under P5 and 2 under P8 | Coded rows already use `APEIs management`, which was in neither | Two labels added to P8 and the `Lists` tab extended. `Data standardisation` was proposed for P5 and rejected — the framework stays closed mid-session |
| 8 | — | `Pelagic ecosystems` exists in the Lists tab and in one coded row | Kept in the framework under P1 Biotic |
| 9 | — | `AEPIs` appears 7 times in column J | Auto-corrected, and the correction noted in Notes |
| 10 | — | Mineral Type is empty in all 158 Coding Matrix rows, and the vocabulary differs three ways across sources | Standard set in §10; existing rows left alone |
| 11 | — | 26 documents carry `_Conf`; nothing previously said how to treat them | §8 — local model only |
| 12 | `Sheet4` was undescribed scratch | Renamed **Other Info**, and now a real output destination with two columns | §5b. Everything worth keeping that is not a research need lands here, instead of sitting in the Coding Matrix with blank coding columns |

**Settled, 31 August 2026:**

- **Mineral Type** is `Cobalt-rich Ferromanganese Crusts`. The other spellings are
  recognised on the way in and rewritten.
- **Geographic Area** is `Northern Mid-Atlantic Ridge`, written out in full.
- **`Environmental thresholds and limits` and `APEIs management`** were added to the
  `Lists` tab — see §13.
- **`Data standardisation` was not adopted.** The framework is closed for this coding
  session; see §9, P5 for where those passages go instead.

---

## 13. Changes made to the Lists tab

The dropdowns are driven by Excel **defined names**, not just by the cells. Typing a
value into a spare cell only works if that cell is already inside the named range.

### Done — two labels added under priority 8

The priority 8 defined name covered only `Lists!$A$89:$A$90`, which was full, so this
took two steps rather than one:

> 1. `Environmental thresholds and limits` into **Lists!A91**
>    and `APEIs management` into **Lists!A92**.
> 2. **Formulas → Name Manager**, the name beginning
>    `_8._The_regulatory_and_management_outputs…`, `Refers to` changed from
>    `=Lists!$A$89:$A$90` to `=Lists!$A$89:$A$92`.

Step 2 is the one that is easy to forget. Without it the labels sit in the sheet but
never appear in the dropdown. **Worth confirming:** click the Subcategory dropdown on a
row coded to priority 8 and check that four options appear, not two.

### Not done, deliberately — `Data standardisation`

`Lists!A66` is empty and already inside the priority 5 range, so this label *could* be
added with a single keystroke. It has not been, and should not be during this coding
session: 158 rows are already coded without it. See §9, priority 5, for where those
passages go instead.

### While you are in there — a hidden character to delete

**Lists!A89** currently reads `Compliance and monitoring` followed by a **non-breaking
space**. It looks identical on screen, but it is a different string from the clean
label, so a correctly-typed value can be rejected by data validation for no visible
reason.

> Click into A89, delete the trailing character, and retype the label cleanly.

The extraction tool already ignores non-breaking spaces when matching labels, so this
will not cause it to flag rows — but it will keep tripping up manual entry until it is
fixed.

### Reference — what the dropdowns currently point at

| Priority | Defined name range | Cells actually used |
|---|---|---|
| 1 | `Lists!$A$14:$A$15` | Biotic, Abiotic — with `Biotic` → `$C$14:$C$23` and `Abiotic` → `$E$14:$E$17` |
| 2 | `Lists!$A$26:$A$31` | full |
| 3 | `Lists!$A$36:$A$41` | full |
| 4 | `Lists!$A$46:$A$57` | full |
| 5 | `Lists!$A$62:$A$66` | A62:A65 — **A66 spare** |
| 6 | `Lists!$A$71:$A$75` | full |
| 7 | `Lists!$A$79:$A$84` | full |
| 8 | `Lists!$A$89:$A$90` | full — **needs extending to $A$92** |

---

## One thing the workbook should fix, unrelated to coding

The `Task 1 Coding Matrix` and `Addressing Research Needs` sheets each carry formatting
and formulas dragged all the way to row 1,048,576. Uncompressed, each sheet is about
344 MB and the calculation chain is another 92 MB. That is why the file is slow to open
and recalculate. Selecting every row below the real data and deleting it, then saving,
will shrink the workbook by well over 99% with no loss of content.
