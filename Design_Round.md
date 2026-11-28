# Full-stack take-home: Warehouse Management System

Build and deploy a working warehouse management application with a **React + TypeScript frontend** and a **Django REST Framework API**. Use any UI component library. We want to understand how you interpret a brief, make engineering decisions, verify your work, and deliver a system you can explain.

You have an approx **100-hour submission window from the assessment invitation email hits your inbox**. Submit the deliverables before midnight (11:59pm) on December 1 2026. 

**Expected active effort: approximately 8–12 hours.** Document unfinished work and trade-offs honestly.

## 1. The warehouse

The warehouse floor is a **5×5 grid**. Columns are labelled **A–E** and rows **1–5**, giving locations such as B2 and E5. **A1 is the transfer point**, where pallets enter and leave the warehouse. The other **24 locations are storage locations**. A storage location holds one pallet.

A shuttle transfers pallets between A1 and storage locations. Operations complete immediately in this application. Physical hardware integration and movement animation are not required. A1 is a transient transfer point: unloading returns a pallet to A1 and removes it from warehouse stock, without a separate tray-clear operation.

Use synthetic data. This is a small engineering exercise; you do not need to build a production warehouse automation platform.

## 2. Users and access

All users log in and can view the warehouse map, pallet details and shuttle status.

| Role | Responsibilities |
| --- | --- |
| **Admin** | Access every feature. Create users, set/reset passwords, assign auditor or technician roles, and remove user access. |
| **Auditor** | Inspect occupancy and pallet placement. View current statistics and historical occupancy on a dashboard. |
| **Technician** | Perform pallet loading and unloading. |

Auditor access is read-only. The auditor dashboard is available to auditors and admins; user administration is available to admins; stock operations are available to technicians and admins. Implement access restrictions on the backend as well as reflecting them in the UI.

## 3. Application workflows

### Warehouse map

Display the entire floor with location labels and a legend. Use **green for free storage locations** and **red for occupied storage locations**, with text or another indicator so colour is not the only way to understand the state. Clearly distinguish transfer point A1. Selecting an occupied location shows its pallet details.

Update the map after the user's operations, and show changes made in another session within **five seconds** while the application is active under normal local/network conditions. Polling is acceptable. The application must be usable on desktop and mobile screens.

### Load

A technician selects Load and enters the following in a dialog:

- Pallet number.
- Barcode.
- Item/product name.
- Quantity.
- Destination storage location.

Submitting represents palletization at A1 followed by shuttle transfer to the selected location. Show the resulting warehouse state and communicate success or failure clearly.

### Unload

A technician selects a storage location and issues Unload. The shuttle returns that location's pallet to A1, and the pallet leaves warehouse stock. Reflect the resulting state in the application.

### Shuttle status

Provide a page showing one shuttle's identifier, status and battery percentage, backed by values stored in the database. All roles can view it. Status editing, battery simulation and hardware communication are not required.

### Auditor dashboard

Show current occupied/free storage counts and a chart showing occupancy and free capacity over the past **seven days**. Supply reproducible sample history and explain how daily values are defined. Include useful pallet and warehouse information for inspection. Historical sample data is acceptable; document how it relates to current state.

## 4. Your engineering decisions

Turn this brief into a coherent specification and implementation. Identify reasonable assumptions about warehouse behaviour, data, permissions and user interactions. Think through validation, workflow constraints, failure scenarios and the consequences of user actions. Implement the safeguards you consider appropriate and explain your decisions and limitations. UI should be mobile responsive also.

Your API routes, database schema, component structure, authentication approach and detailed validation policy are your choices. We do not supply an endpoint contract, a database design, reference code or prescribed test cases. Where the brief deliberately leaves a decision open, different reasonable designs are acceptable. Your documentation should make the decision clear and your code should implement it consistently. Assumptions cannot remove the features and role responsibilities explicitly requested above.

Store warehouse and account state persistently. A static mock-up or browser-only simulation is not a substitute for a functioning frontend, API and database. Additional features are optional and should not displace the requested workflows. Elaborate infrastructure and hardware simulation are unnecessary.

## 5. AI policy and technical ownership

**AI assistance is unrestricted.** You may use any coding agent, assistant, model or editor, including free, paid, hosted and local tools, for planning, implementation, tests, documentation, debugging and deployment. Paid AI access is optional; tool choice, subscription cost, token counts and the amount of manually typed code do not earn marks.

You are responsible for the complete submission, including AI-generated code and documentation. Understand how its frontend, API, database, authentication, deployment and tests fit together. Do not submit a system you cannot explain merely because an agent generated it successfully.

**Subsequent interviews may be conducted without AI assistance.** You may be asked to navigate your code, explain design choices and trade-offs, diagnose a failure, or make a small change. Expect questions about any part of the submitted system.

Summarize your actual AI workflow and verification in `AI_USAGE.md`. Full conversation exports, private prompts, token logs and subscription details are not required. You may use AI to prepare the documentation, but it must accurately describe the submitted code and work performed. If you did not use AI, state that plainly.

Libraries, templates and reusable components are allowed with appropriate attribution. Identify substantial pre-existing work and your contribution. Do not submit another applicant's completed assessment as your own or have another person complete it for you.

## 6. Candidate-authored Playwright tests

Design your own **Playwright end-to-end testing approach** in the UI repository. Decide which workflows, roles and failure scenarios to cover, how to prepare data, and how to assert outcomes. Tests must exercise your running local UI and API. A separate API test suite is welcome but is not required.

We do not prescribe test names, scenarios or a test count. **One actually executed, passing Playwright test is sufficient for the basic test-execution condition.** The usefulness of its assertions, integration coverage and repeatability will be reviewed separately. A passing report is not treated as proof that every application feature works, and more test cases do not automatically earn more marks.

Include a reproducible command and recorded results. Disclose failing or skipped tests and known gaps rather than fabricating results. A setup or test failure is recorded, but does not automatically prevent the source code from being reviewed. Execution reproducibility and test success are recorded separately: a runnable suite can earn delivery credit even when it exposes failures. Those failures remain visible; a suite with no passing test does not meet the basic passing-test expectation.

## 7. Public repositories and local execution

Provide **two public GitHub repositories**, one for the UI and one for the API, with each application at its repository root. Both must be accessible without login or an access invitation. Evaluation uses the exact commits you submit in the form. Everything beyond is ignored.

The following execution conventions let us start different implementations. They do not prescribe your application API or business design.

### API repository

- Include `manage.py`, `requirements.txt`, migrations, and a backend `README.md` describing setup and supported Python version.
- Support **SQLite for local evaluation**, honouring `SQLITE_PATH` as the database file path. Hosted deployment may use another persistent relational database. Document material differences between local and deployed operation.
- Support `python manage.py migrate --noinput` and `python manage.py runserver 127.0.0.1:<port> --noreload`.
- Prepare demo accounts and warehouse/history data reproducibly on a fresh database. Describe any additional commands in `evaluation.json`.
- Repeating setup must not duplicate demo accounts or unnecessarily destroy existing non-demo data. A destructive reset, if offered, must be clearly separate and limited to an explicitly selected evaluation database.

### UI repository

- Include `package.json` with application and Playwright dependencies. Document the supported Node.js version.
- Support `npm install` and `npm start`. Honour `HOST` and `PORT` for the development server.
- Provide `npm test` as the default noninteractive Playwright command, or specify an alternative in the submission form.
- Use Chromium for the evaluation suite. The evaluator installs it through Playwright.
- Read `API_BASE_URL` for the local API and `UI_BASE_URL` / `BASE_URL` for the UI test target. The evaluator also supplies `VITE_API_BASE_URL` and `REACT_APP_API_BASE_URL`; map the appropriate value into your frontend configuration.
- Include a **full Playwright JSON reporter**, respecting `PLAYWRIGHT_JSON_OUTPUT_FILE`. Do not produce a failure-only report. Commands must finish, return an appropriate exit code and need no interactive input.

For example, a Playwright configuration may include:

```ts
reporter: [['list'], ['json', { outputFile: process.env.PLAYWRIGHT_JSON_OUTPUT_FILE }]],
use: { baseURL: process.env.UI_BASE_URL },
```

The evaluator starts the UI and API before running tests. Do not start a competing server from Playwright's `webServer` configuration during evaluation.

### Additional setup configuration

Either repository may include `evaluation.json` with `env`, `setup_commands` and `ready_path`. Setup runs after dependency installation and API migrations, before either server starts. API setup commands run first and have the Python virtual environment on `PATH`.

```json
{
  "env": {
    "DJANGO_ALLOWED_HOSTS": "127.0.0.1,localhost",
    "CORS_ALLOWED_ORIGINS": "{ui_url}"
  },
  "setup_commands": ["python manage.py seed_demo"],
  "ready_path": "/health/"
}
```

This is an example: `seed_demo` is a command you implement, not an existing required Django command. All three configuration keys are optional. Without `ready_path`, the evaluator checks `/`; the selected readiness path must return a successful HTTP response without authentication when the application is ready.

Environment values support `{api_url}`, `{ui_url}`, `{api_port}`, `{ui_port}` and `{workspace}` placeholders. Escape literal braces as `{{` and `}}`. UI and API entries are combined, with UI entries taking precedence for shared names. Evaluator-supplied base URLs, ports and database path take precedence. Do not put real passwords or secrets in this file. Do not set `EVAL_*` or `GIT_*` variables or override system/tool variables such as `PATH`, `HOME`, `PYTHONPATH`, `NODE_OPTIONS` or `OPENAI_API_KEY`; the runner rejects these overrides. Demo credentials are supplied separately as described below.

### Demo accounts and local credentials

Create these three hosted demo users:

| Role | Hosted username | Local setup reads |
| --- | --- | --- |
| Admin | `demo_admin` | `EVAL_ADMIN_USERNAME`, `EVAL_ADMIN_PASSWORD` |
| Auditor | `demo_auditor` | `EVAL_AUDITOR_USERNAME`, `EVAL_AUDITOR_PASSWORD` |
| Technician | `demo_technician` | `EVAL_TECHNICIAN_USERNAME`, `EVAL_TECHNICIAN_PASSWORD` |

Choose a **different disposable hosted password for each account**, between **12 and 128 characters with no whitespace**. Submit each password in its separate form field. There is **no universal default password**. Keep hosted passwords out of the public repositories, documentation and test logs.

For local evaluation, the organizer supplies all six `EVAL_*` values as environment variables. Your seed/setup code must read them, create or update the corresponding demo accounts, and make them usable by your Playwright suite. Your tests must read these variables instead of embedding hosted credentials. When testing locally yourself, supply your own disposable values through your shell or an uncommitted environment file. Document variable names and setup steps; examples should contain placeholders only.

## 8. Hosted demonstration

Submit working **HTTPS UI and API URLs** and a browser login URL. The UI must connect to the hosted API. Use legitimate free infrastructure: completing this assessment must require **no hosting payment, payment card, paid external API or custom domain**. AI tools used during development may be free or paid at your discretion.

Choose providers appropriate to your stack and their current terms. No specific provider is mandatory. Do not rely on an ephemeral server filesystem for durable hosted data. Free-tier sleep and ordinary cold starts are acceptable; document them.

Keep the demo accessible for **14 days after the submission deadline** where the free provider permits. Do not purchase an upgrade for uptime. If a provider outage, expiry or access restriction prevents this, contact the coordinator and preserve the submitted source and reproducible setup for review. Report known deployment limitations in the form.

## 9. Documentation

Keep the primary documents at the **UI repository root**, and link the API repository's setup README. Concise, accurate explanations are preferable to extensive generated prose.

| File | Include |
| --- | --- |
| `README.md` | Project overview; links to both repositories and hosted services; supported runtimes; install/start/migrate/seed instructions; environment variables; test command and results; known limitations. List demo usernames, but not hosted passwords. |
| `DESIGN.md` | Your interpretation of the brief; architecture and data relationships; important workflows and permissions; assumptions, validation and failure-handling decisions; trade-offs; deferred work. Explain the historical chart's meaning. |
| `AI_USAGE.md` | Tools used or no-AI declaration; the tasks they supported; how you checked outputs; concrete corrections or verification steps; remaining uncertainty. |

Include `.env.example` files with placeholder values where useful. Use synthetic records and avoid confidential employer code, production credentials, private keys and personal data.

## 10. Submission

Use the **Google Form linked in your invitation email**. Supply:

1. Both public GitHub repository URLs and a **full 40-character commit SHA for each**. Branch names, abbreviated hashes and links to changing `HEAD` are insufficient.
2. Hosted UI URL, hosted API URL and browser login URL.
3. The three demo usernames and their three passwords in separate fields.
4. Your UI Playwright command and the repository-relative path of the primary README in the UI repository (`README.md`). The README should link to the committed `DESIGN.md` and `AI_USAGE.md`; separate documentation URLs are not required in the form.
5. Any deployment limitations, known incomplete features and requested submission declaration.

Only one submission is allowed. 

## 11. Evaluation and follow-up

We will run your submitted setup and Playwright suite and review the source code and documentation, including through approved AI-assisted review, to support shortlisting. We do not require fixed application APIs or prescribed test cases. Test quality and engineering reasoning are assessed separately from the suite's reported pass/fail result. Hosted demonstrations may also be checked manually, particularly for shortlisted candidates.

Different reasonable designs are considered on their merits. Findings must relate to the stated brief or engineering-quality dimensions. Our team will review important uncertainties and suspected issues. 

Be ready to discuss your submitted code and decisions in subsequent interviews, including without AI assistance.
