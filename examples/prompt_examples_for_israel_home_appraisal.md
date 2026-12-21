# Prompt Examples (`israel-home-appraisal`)

Ready-to-use prompts for running, extending, and validating the `israel-home-appraisal` skill across different Israeli property types and market densities.

> **Repo & Install Note:** This file lives under `examples/` for GitHub documentation and local testing only. It contains **no** real personal data or property-specific exports. When installing the skill into your agent, copy only `SKILL.md` and `references/` (see the installation snippet at the bottom) so this file does not consume skill context.

---

## 1. Minimal Kickoff — Address Only (Hebrew, Interactive)

Best when you are just starting out and only have a street address. The agent will guide you step-by-step from Phase 0 through Phase 8.

~~~markdown
השתמש ב-skill בשם `israel-home-appraisal` כדי לבצע הערכת שווי וניתוח כדאיות לפני הגשת הצעת מחיר על נכס שאני שוקל לרכוש:
- כתובת: <הזן כתובת מלאה ויישוב>
- תפקיד: קונה (buyer)
- מחיר מבוקש (אם ידוע): <סכום בש"ח או השאר ריק>
- פרטים הידועים לי כרגע (אופציונלי): <סוג נכס, שיפוץ משוער, ליקויים/השלמות מתוכננות, מקור המידע>

הנחה אותי שלב-אחרי-שלב החל מ-Phase 0 וציין בדיוק אילו קבצים ונתונים עליי להוציא מכל אתר ממשלתי.
~~~

---

## 2. Detached House in a Village / Moshav — Sparse Market & Unverified Claims (English)

Demonstrates **Category A** routing, shared-gush boundary awareness, `provenance` tagging (`broker_verbal` vs. `user_estimate`), buyer CapEx separation, and legal/permit risk handling.

~~~markdown
Run the `israel-home-appraisal` skill from Phase 0 to Phase 8 for a detached house I am considering buying.

Subject inputs:
- Identifier: Gush <GUSH>, Parcel <PARCEL>, Sub-parcel <SUB> (<Settlement Name>)
- Role: buyer
- Asking price: <ASKING_PRICE> NIS
- Qualitative notes & provenance:
  - Physical specs: detached single-family house, ~<BUILT_SQM> sqm built, built around <YEAR_BUILT> (cross-verify against Tax Authority export and GovMap).
  - Renovation (`broker_verbal`, no invoices or permits seen yet): major renovation around <RENO_YEAR> (infrastructure + finishes, built area unchanged), no pool, no pergola.
  - Permit / legal risk (`broker_verbal`): <describe unpermitted change, e.g., enlarged exterior windows or enclosed terrace>; broker claims sellers will legalize before closing.
- Planned immediate buyer CapEx (`user_estimate` — no contractor quotes yet):
  - <e.g., rolling shutters throughout>
  - <e.g., new pergola>
  - <e.g., deck replacement / storage floor / cosmetic repairs>
- Attached files: raw Tax Authority `.xls` exports for primary gush(im) `<GUSH_1>`, `<GUSH_2>`, `<GUSH_3>` + GovMap screenshot of the subject parcel card and orthophoto.

Follow every forensic check, mark `broker_verbal` claims clearly with downside sensitivity, and generate `<slug>_dashboard.html` at Phase 8. Pause only when you need parcel geometry or boundary confirmations missing from the attachments.
~~~

---

## 3. Urban Apartment / Condo — Dense Market & Yield Check (Hebrew)

Demonstrates **Category C** routing (skips GovMap lot-size lookups for standard towers), condo-specific physical adjustments, Hedonic OLS (`M6`), and optional Gross-Yield check (`M7`).

~~~markdown
הרץ את ה-skill `israel-home-appraisal` (Phases 0–8) להערכת שווי דירת מגורים לקראת הצעת מחיר:
- כתובת / מזהה: <עיר, שכונה, רחוב ומספר בית, או גוש/חלקה/תת-חלקה>
- תפקיד: קונה (buyer)
- מחיר מבוקש: <סכום בש"ח>
- פרטי הדירה (ציין מקור — `user_observed` / `broker_verbal` / `verified_doc`):
  - קומה <קומה> מתוך <סה"כ קומות>, מעלית: <כן/לא>
  - שטח בנוי נטו (מ"ר) + מרפסת שמש / גינה / גג (מ"ר): <פרטים>
  - חניה רשומה: <כמות וסוג>, מחסן רשום: <מ"ר או ללא>, ממ"ד: <כן/לא>
  - כיווני אוויר / חזית: <פרטים>
  - שנת בנייה וסטטוס תמ"א / פינוי-בינוי (אם רלוונטי): <פרטים>
  - שיפוץ אחרון ו-CapEx נדרש (`user_estimate`): <פרטים>
- שכר דירה חודשי משוער לדירה דומה באזור (לצורך בדיקת תשואה M7): <סכום בש"ח או ללא>
- קבצים מצורפים: ייצוא עסקאות מרשות המסים לגוש(ים) <מספר גוש> (סוג נכס: `דירת מגורים`, ללא סינון לפי שם יישוב).
~~~

---

## 4. Semi-Detached / Duplex on Undivided Plot (`מושע`), No Asking Price (English)

Demonstrates **Category B** routing, `part_sold = 0.50` disambiguation (preventing accidental price doubling), orthophoto split verification, and graceful handling when `asking_price` is unknown (`null`).

~~~markdown
Use the `israel-home-appraisal` skill to establish a fair market value range for a semi-detached duplex unit (no asking price yet):
- Identifier: Gush <GUSH>, Parcel <PARCEL>, Sub-parcel <SUB> (<Settlement Name>)
- Role: <buyer | seller>
- Asking price: none (null — anchor negotiation/listing bands strictly on μ − CapEx)
- Ownership / registration note: undivided shared parcel (`מושע`), historically traded as `part_sold = 0.50` per full dwelling unit (please verify via repeat sales and orthophoto).
- Known condition (`user_observed`): built around <YEAR_BUILT>, standard upkeep, no major structural renovation, small yard (~<HALF_LOT_OR_MEASURED> sqm).
- Attachments: raw Tax Authority gush exports (`<GUSH_LIST>`) + GovMap `חלקות` card & orthophoto showing both dwellings.

Explicitly verify whether `part_sold = 0.50` represents a complete dwelling unit before computing medians or residual land values, and omit asking-price markers cleanly from the HTML dashboard.
~~~

---

## 5. Blind Validation / Regression Test Prompt (Generic, English)

Run this in a **fresh session/sub-agent** (zero prior conversation history) whenever you update `SKILL.md`, `references/adapters_and_schema.md`, or `references/dashboard_blueprint.md` to confirm the workflow executes cleanly and passes every QA gate.

~~~markdown
You are executing a blind validation run of the `israel-home-appraisal` skill.
Follow `SKILL.md`, `references/adapters_and_schema.md`, and `references/dashboard_blueprint.md` strictly from Phase 0 to Phase 8. Do NOT skip forensic checks or rely on prior knowledge of the target settlement.

Subject inputs (Phase 0 already provided):
- Identifier: Gush <GUSH>, Parcel <PARCEL>, Sub-parcel <SUB> (<Settlement Name>)
- Role: buyer
- Asking price: <ASKING_PRICE> NIS
- Qualitative notes & provenance:
  - Physical type/size: <detached | duplex | condo>, ~<BUILT_SQM> sqm built, year built <YEAR_BUILT> (cross-verify against Tax Authority export & GovMap).
  - Renovation (`broker_verbal`, no invoices/permits): <year, scope, pool/pergola notes>.
  - Permit/legal risk (`broker_verbal`): <unpermitted item & broker statement, or "none reported">.
- Planned immediate buyer CapEx (`user_estimate` — no contractor quotes yet): <comma-separated items>.
- Attachments: raw Tax Authority gush exports (`<GUSH_1>`, `<GUSH_2>`, ...) + optional GovMap card/screenshot. Proxy-trend gushim: <none yet | list files>.

Run Phases 0–8 step by step (pause ONLY when you genuinely need missing parcel geometry, shared-gush boundaries, or orthophoto confirmations not present in the attachments). At the end, report:
1. **Exact data counts & forensic audit:** raw → deduplicated → primary → valid → excluded (with reasons), plus explicit checks for exemption-cap splits, `DECLARED_FULL_DEAL_DUPLICATED`, `YEAR_BUILT_REGRESSION`, lot-area == built-area errors, shared-lot `0.50` duplexes, and `יישוב` mislabeling.
2. **Live statutory & macro lookups:** active VAT rate, single-home Mas Shevach exemption caps for every year in the exports, and full CBS national + matching district index series with separate peaks/drawdowns (mark any interpolated periods as `Provisional (Interpolated)` and note latest provisional CBS releases).
3. **Model & uncertainty table:** active methods (explicitly verify `M4` eligibility under `span >= 5.0 yrs`, `t2 <= 24 mo`, similar built area, cooled `P2`, and zero `YEAR_BUILT_REGRESSION` flags — deactivate and re-normalize if `< 2` pairs qualify), normalized weights, `μ`, `σ_within`, `σ_between`, `σ_total`, rejected naive independent SE, 68%/80%/95% credibility bands, `μ − CapEx`, Ask `z`-score/percentile, unverified-renovation downside check, and percentage-based bid bands from `bid_strategy_params` (with elevated-risk flag and economic rebuild ceiling cap when active).
4. **Generated `<slug>_dashboard.html`:** single-file HTML driven strictly by one inline `APPRAISAL_BUNDLE` JSON object, passing every item in `references/dashboard_blueprint.md`'s Pre-Delivery QA Checklist (explicitly confirm `CapEx` sliders move the Forest Plot overlays without changing `σ_total`, and no hardcoded fixed-NIS bid offsets exist).
~~~

---

## 6. Phase 5B Follow-Up — Adding Proxy-Gush Exports for Time-Trend Slope (Hebrew)

Use this in an existing appraisal session when local recent volume (`<=24–36 months`) is thin and you export 2–4 nearby comparable gushim solely to measure market cooling/appreciation (`r_time`).

~~~markdown
בהמשך להערכת השווי הפעילה שלנו, מצורפים ייצואים מרשות המסים עבור גושים סמוכים בעלי פרופיל דומה (`source_role = "trend_proxy"`):
- גוש <GUSH_A> (<יישוב/שכונה>)
- גוש <GUSH_B> (<יישוב/שכונה>)
- גוש <GUSH_C> (<יישוב/שכונה>)

אנא בצע את פרוטוקול Phase 5B:
1. נקה כל גוש לפי כללי Phase 4 וסמן את כל העסקאות כ-`trend_proxy` בלבד — **אל** תערבב אותן בממוצעים האבסולוטיים של הנכס (M1/M2/M5).
2. חשב שיפוע זמן מקומי (`r_time`, חצי-שנתי) באמצעות Hedonic Time-Dummy עם אפקט קבוע לכל אשכול `gush × settlement label`; הצג אינדקס מכירות חוזרות (BMN) על זוגות באותו שטח בנוי וללא `YEAR_BUILT_REGRESSION` כבדיקה אבחונית בלבד (לא משוקלל).
3. השווה את הירידה/עלייה מהשיא בעקומת הגושים הסמוכים מול מדד הלמ"ס המחוזי והארצי.
4. הוסף מצב `עקומת גושים סמוכים (Proxy)` לכרטיס המאקרו בדשבורד ודווח איך התעדכנו `μ`, `σ_total`, `μ − CapEx` וטווחי ההצעה.
~~~

---

## Installing the Skill *Without* `examples/`

When copying this repository into your agent's local skills directory, exclude `examples/` (and `README.md` / `.gitignore` if desired):

~~~bash
mkdir -p ~/.claude/skills/israel-home-appraisal
cp israel-home-appraisal/SKILL.md ~/.claude/skills/israel-home-appraisal/
cp -r israel-home-appraisal/references ~/.claude/skills/israel-home-appraisal/
~~~