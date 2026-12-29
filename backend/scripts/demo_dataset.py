# ruff: noqa: E501  -- long fictional content strings
"""Static content for the enriched Meridian Auto demo tenant.

All people, companies and data here are fictional.
"""

TEAM = [
    # (name, email, role_code)
    ("Elena Vasquez", "elena.vasquez@meridianauto.demo", "manager"),
    ("Marcus Chen", "marcus.chen@meridianauto.demo", "manager"),
    ("Aisha Okafor", "aisha.okafor@meridianauto.demo", "tester"),
    ("Daniel Kim", "daniel.kim@meridianauto.demo", "tester"),
    ("Sofia Rossi", "sofia.rossi@meridianauto.demo", "tester"),
]
TEAM_PASSWORD = "DemoTeam!2026"

# Each project: metadata, modules -> [(case title, priority, expected result)],
# requirements -> [(module, title, description)], defects.
PROJECTS = [
    {
        "name": "Auto Insurance Claims Platform",
        "existing": True,
        "release": "Claims 3.4",
        "modules": {
            "FNOL Intake": (
                "claimant",
                [
                    (
                        "FNOL captures multiple vehicle photos up to 10 MB each",
                        "High",
                        "All photos upload, thumbnails render and are attached to the claim",
                    ),
                    (
                        "FNOL rejects incident date earlier than policy inception",
                        "High",
                        "Validation message is shown and no claim is created",
                    ),
                    (
                        "Agent can submit FNOL on behalf of a policyholder",
                        "Medium",
                        "Claim is created with the agent recorded as submitter",
                    ),
                    (
                        "FNOL auto-populates vehicle details from policy",
                        "Medium",
                        "Make, model and VIN are pre-filled and read-only",
                    ),
                    (
                        "Third-party driver details are optional for single-vehicle loss",
                        "Low",
                        "Form submits without third-party fields",
                    ),
                    (
                        "Duplicate FNOL for same policy and date is flagged",
                        "High",
                        "A duplicate warning is displayed before submission",
                    ),
                ],
            ),
            "Adjudication": (
                "claims adjuster",
                [
                    (
                        "Adjuster can request additional documents from claimant",
                        "Medium",
                        "Claimant receives a document request and claim moves to Pending Info",
                    ),
                    (
                        "Reserve amount above authority limit requires supervisor approval",
                        "Critical",
                        "Claim is routed to a supervisor queue and reserve is not applied",
                    ),
                    (
                        "Denied claim records a mandatory denial reason",
                        "High",
                        "Denial cannot be saved without a reason code",
                    ),
                    (
                        "Claim history shows every status transition with actor",
                        "Medium",
                        "Each transition lists timestamp, actor and comment",
                    ),
                    (
                        "Reopened claim retains original claim number",
                        "Medium",
                        "Claim number is unchanged after reopening",
                    ),
                    (
                        "Adjuster workload view lists open claims by age",
                        "Low",
                        "Claims are sorted oldest first with age in days",
                    ),
                ],
            ),
            "Fraud Screening": (
                "fraud analyst",
                [
                    (
                        "Claims filed within 30 days of inception are flagged for review",
                        "High",
                        "Claim carries an early-claim fraud indicator",
                    ),
                    (
                        "Repeat claimant across policies raises a fraud score",
                        "High",
                        "Fraud score increases and analyst is notified",
                    ),
                    (
                        "Analyst can clear a fraud flag with justification",
                        "Medium",
                        "Flag is cleared and justification is stored in history",
                    ),
                    (
                        "Fraud indicators are hidden from the claimant portal",
                        "Critical",
                        "No fraud data is visible in claimant-facing screens",
                    ),
                    (
                        "Bulk fraud rule re-evaluation completes for open claims",
                        "Medium",
                        "All open claims are re-scored and a summary is produced",
                    ),
                    (
                        "Fraud score breakdown lists contributing rules",
                        "Low",
                        "Each contributing rule and weight is displayed",
                    ),
                ],
            ),
            "Settlement & Payout": (
                "claims adjuster",
                [
                    (
                        "Approved claim generates a settlement letter",
                        "High",
                        "A PDF settlement letter is generated with correct amounts",
                    ),
                    (
                        "Payout is split between policyholder and lienholder",
                        "High",
                        "Two payment instructions are created with correct split",
                    ),
                    (
                        "Deductible is subtracted from settlement amount",
                        "Critical",
                        "Net payout equals approved amount minus deductible",
                    ),
                    (
                        "Partial payment leaves claim in Open status",
                        "Medium",
                        "Claim remains Open with remaining balance shown",
                    ),
                    (
                        "Payout to closed bank account fails gracefully",
                        "Medium",
                        "Payment is marked failed and adjuster is alerted",
                    ),
                    (
                        "Settlement cannot exceed policy coverage limit",
                        "Critical",
                        "Settlement above the limit is rejected with a clear message",
                    ),
                ],
            ),
        },
        "requirements": [
            (
                "FNOL Intake",
                "Claims — photo and document evidence at FNOL",
                "Claimants must be able to attach up to 20 photos or documents (max 10 MB each) during First Notice of Loss.",
            ),
            (
                "Adjudication",
                "Claims — reserve authority limits",
                "Reserves above an adjuster's authority limit must be routed for supervisor approval before being applied.",
            ),
            (
                "Fraud Screening",
                "Claims — automated fraud indicators",
                "The system must flag claims matching configured fraud rules and expose the score only to internal users.",
            ),
            (
                "Settlement & Payout",
                "Claims — settlement calculation",
                "Settlement must apply deductibles, coverage limits and lienholder splits before payment instructions are issued.",
            ),
            (
                "Settlement & Payout",
                "Claims — payment failure handling",
                "Failed payouts must be retried or escalated without closing the claim.",
            ),
            (
                "FNOL Intake",
                "Claims — duplicate claim detection",
                "The system must warn when an FNOL matches an existing claim on the same policy and incident date.",
            ),
        ],
        "defects": [
            ("Settlement letter shows deductible twice in breakdown", "High", "Closed"),
            ("Fraud score not recalculated after claimant address change", "Medium", "Fixed"),
            ("Supervisor queue does not refresh after reserve approval", "Medium", "Open"),
            ("FNOL photo upload times out on slow mobile connections", "High", "New"),
            ("Claim history missing actor for system-generated transitions", "Low", "Verified"),
        ],
    },
    {
        "name": "Policy Issuance Modernization",
        "priority": "High",
        "status": "On Track",
        "budget": 420000,
        "region": "North America",
        "release": "Policy Issuance 2.0",
        "modules": {
            "Quote to Bind": (
                "agent",
                [
                    (
                        "Quote converts to policy after successful payment",
                        "Critical",
                        "Policy is issued with status Active and a policy number",
                    ),
                    (
                        "Bind is blocked when mandatory driver licence is missing",
                        "High",
                        "Bind button is disabled and missing fields are highlighted",
                    ),
                    (
                        "Quote expires after 30 days and cannot be bound",
                        "High",
                        "Expired quote shows a re-quote prompt",
                    ),
                    (
                        "Agent commission is recorded at bind",
                        "Medium",
                        "Commission entry is created with the correct rate",
                    ),
                    (
                        "Multi-vehicle quote binds all vehicles together",
                        "Medium",
                        "All vehicles appear on the issued policy",
                    ),
                    (
                        "Bind confirmation email is sent to policyholder",
                        "Low",
                        "Email with policy summary is delivered",
                    ),
                    (
                        "Back-dated effective date requires underwriter override",
                        "High",
                        "Bind is held until an underwriter approves",
                    ),
                    (
                        "Quote reference is preserved on the issued policy",
                        "Low",
                        "Policy shows the originating quote reference",
                    ),
                ],
            ),
            "Policy Documents": (
                "policy administrator",
                [
                    (
                        "Policy schedule PDF lists all covered vehicles",
                        "High",
                        "Every vehicle with VIN appears in the schedule",
                    ),
                    (
                        "Certificate of insurance uses the correct state template",
                        "Critical",
                        "Certificate matches the template for the risk state",
                    ),
                    (
                        "ID cards are generated for each insured vehicle",
                        "Medium",
                        "One ID card per vehicle is produced",
                    ),
                    (
                        "Document regeneration after endorsement keeps version history",
                        "Medium",
                        "Previous document versions remain downloadable",
                    ),
                    (
                        "Documents are watermarked as SPECIMEN in test environments",
                        "Low",
                        "Non-production documents show a SPECIMEN watermark",
                    ),
                    (
                        "Large fleet policy document renders within 10 seconds",
                        "Medium",
                        "PDF for a 50-vehicle policy is produced within 10 seconds",
                    ),
                    (
                        "Policy documents are available in the customer portal",
                        "High",
                        "Documents appear under My Policies within one minute",
                    ),
                    (
                        "Cancelled policy documents show cancellation stamp",
                        "Medium",
                        "Cancellation date is stamped on all documents",
                    ),
                ],
            ),
            "Endorsements": (
                "policy administrator",
                [
                    (
                        "Add driver endorsement recalculates premium pro-rata",
                        "High",
                        "Premium change is pro-rated for the remaining term",
                    ),
                    (
                        "Remove vehicle endorsement issues a refund",
                        "High",
                        "Refund amount matches the unused premium",
                    ),
                    (
                        "Address change endorsement re-rates territory factor",
                        "Medium",
                        "New territory factor is applied to the premium",
                    ),
                    (
                        "Endorsement effective date cannot precede policy start",
                        "Medium",
                        "Validation error is displayed",
                    ),
                    (
                        "Out-of-sequence endorsement is applied in date order",
                        "High",
                        "Premium reflects endorsements in effective-date order",
                    ),
                    (
                        "Coverage increase requires underwriting referral above threshold",
                        "Critical",
                        "Endorsement is referred and not applied automatically",
                    ),
                    (
                        "Endorsement summary shows before and after values",
                        "Low",
                        "Changed fields display old and new values",
                    ),
                    (
                        "Endorsement audit entry records the requesting user",
                        "Low",
                        "Audit trail lists the user and timestamp",
                    ),
                ],
            ),
            "Renewals": (
                "policy administrator",
                [
                    (
                        "Renewal offer is generated 45 days before expiry",
                        "High",
                        "Renewal offer is created on day 45",
                    ),
                    (
                        "Renewal applies latest rating tables",
                        "Critical",
                        "Renewal premium uses the current rate version",
                    ),
                    (
                        "No-claims discount increases at renewal",
                        "High",
                        "Discount tier increases by one level",
                    ),
                    (
                        "Lapsed policy cannot be renewed without reinstatement",
                        "Medium",
                        "Renewal is blocked with a reinstatement prompt",
                    ),
                    (
                        "Auto-renewal charges the stored payment method",
                        "High",
                        "Payment is captured and renewal is issued",
                    ),
                    (
                        "Renewal reminder emails are sent at 30 and 7 days",
                        "Low",
                        "Two reminders are sent on schedule",
                    ),
                    (
                        "Non-renewal notice includes the statutory reason",
                        "Medium",
                        "Notice includes a reason code and regulatory text",
                    ),
                    (
                        "Renewal preserves existing endorsements",
                        "Medium",
                        "All active endorsements carry over to the renewed term",
                    ),
                ],
            ),
        },
        "requirements": [
            (
                "Quote to Bind",
                "Issuance — bind only after payment confirmation",
                "A policy may only be issued once the initial premium payment is confirmed by the payment gateway.",
            ),
            (
                "Quote to Bind",
                "Issuance — quote validity period",
                "Quotes are valid for 30 days; expired quotes require re-rating before bind.",
            ),
            (
                "Policy Documents",
                "Issuance — state-specific certificates",
                "Certificates of insurance must use the template mandated by the risk state.",
            ),
            (
                "Policy Documents",
                "Issuance — document versioning",
                "Every document regeneration must preserve prior versions for audit.",
            ),
            (
                "Endorsements",
                "Issuance — pro-rata premium adjustment",
                "Mid-term changes must adjust premium pro-rata to the remaining term.",
            ),
            (
                "Endorsements",
                "Issuance — underwriting referral thresholds",
                "Coverage increases above configured thresholds require underwriter approval.",
            ),
            (
                "Renewals",
                "Issuance — renewal offer generation",
                "Renewal offers must be generated 45 days before expiry using the latest rating tables.",
            ),
            (
                "Renewals",
                "Issuance — no-claims discount progression",
                "Claim-free policies progress one no-claims discount tier at each renewal.",
            ),
        ],
        "defects": [
            (
                "Certificate template falls back to default for newly added states",
                "Critical",
                "Open",
            ),
            ("Pro-rata refund rounds down instead of to nearest cent", "Medium", "Fixed"),
            ("Renewal offer generated twice for policies with two vehicles", "High", "Closed"),
            ("Endorsement summary omits removed driver", "Low", "New"),
            (
                "Bind confirmation email shows quote number instead of policy number",
                "Medium",
                "Verified",
            ),
            ("Back-dated bind bypasses underwriter override for agents", "High", "Open"),
            ("ID cards missing for vehicles added by endorsement", "Medium", "Closed"),
        ],
    },
    {
        "name": "Premium Rating Engine",
        "priority": "Critical",
        "status": "At Risk",
        "budget": 610000,
        "region": "North America",
        "release": "Rating Engine 5.1",
        "modules": {
            "Base Rate Calculation": (
                "underwriter",
                [
                    (
                        "Base premium uses vehicle symbol and territory",
                        "Critical",
                        "Base premium matches the rating table for symbol and territory",
                    ),
                    (
                        "Rate table version is selected by effective date",
                        "Critical",
                        "Premium uses the table effective on the policy start date",
                    ),
                    (
                        "Missing territory code falls back to state default",
                        "High",
                        "State default territory factor is applied and logged",
                    ),
                    (
                        "Commercial-use vehicles apply a usage surcharge",
                        "High",
                        "Usage surcharge is added to the base premium",
                    ),
                    (
                        "Premium is rounded to the nearest whole currency unit",
                        "Medium",
                        "Final premium has no fractional amount",
                    ),
                    (
                        "Rating response time stays under 500 ms",
                        "Medium",
                        "95th percentile response is below 500 ms",
                    ),
                    (
                        "Electric vehicles use the EV symbol table",
                        "Medium",
                        "EV symbol factors are applied",
                    ),
                    (
                        "Classic cars are excluded from standard rating",
                        "Low",
                        "Request is routed to specialty rating",
                    ),
                ],
            ),
            "Discounts & Surcharges": (
                "underwriter",
                [
                    (
                        "Multi-policy discount applies when home policy exists",
                        "High",
                        "10% multi-policy discount is applied",
                    ),
                    (
                        "Telematics discount is capped at 25%",
                        "High",
                        "Discount never exceeds 25% regardless of score",
                    ),
                    (
                        "Young driver surcharge applies under age 25",
                        "Critical",
                        "Surcharge matches the age band table",
                    ),
                    (
                        "At-fault accident surcharge lasts three years",
                        "High",
                        "Surcharge drops off after three claim-free years",
                    ),
                    (
                        "Good student discount requires valid GPA evidence",
                        "Medium",
                        "Discount is pending until evidence is verified",
                    ),
                    (
                        "Discount stacking follows configured precedence",
                        "Critical",
                        "Discounts are applied in configured order",
                    ),
                    (
                        "Anti-theft device discount applies per vehicle",
                        "Low",
                        "Each qualifying vehicle receives the discount",
                    ),
                    (
                        "Surcharge reasons appear on the quote breakdown",
                        "Medium",
                        "Every surcharge is itemised with its reason",
                    ),
                ],
            ),
            "No-Claims Discount": (
                "underwriter",
                [
                    (
                        "NCD tier 0 applies to new drivers",
                        "High",
                        "New driver receives 0% no-claims discount",
                    ),
                    (
                        "NCD steps back two tiers after an at-fault claim",
                        "Critical",
                        "Tier decreases by two levels",
                    ),
                    (
                        "Protected NCD is retained after one claim",
                        "High",
                        "Tier is unchanged when NCD protection is purchased",
                    ),
                    (
                        "NCD proof from previous insurer is accepted",
                        "Medium",
                        "Transferred NCD years are applied after verification",
                    ),
                    (
                        "NCD cannot exceed the maximum tier",
                        "Medium",
                        "Tier stays at maximum after further claim-free years",
                    ),
                    (
                        "Not-at-fault claim does not affect NCD",
                        "High",
                        "Tier is unchanged after a not-at-fault claim",
                    ),
                    (
                        "NCD history is visible on the policy record",
                        "Low",
                        "Each renewal's tier is listed with dates",
                    ),
                    (
                        "NCD changes trigger a premium re-rate at renewal",
                        "Medium",
                        "Renewal premium reflects the new tier",
                    ),
                ],
            ),
            "Rating API": (
                "integration client",
                [
                    (
                        "Rating API rejects requests without an API key",
                        "Critical",
                        "HTTP 401 is returned",
                    ),
                    (
                        "Rating API validates VIN format",
                        "High",
                        "HTTP 422 with a field-level error for invalid VIN",
                    ),
                    (
                        "Rating API returns an itemised premium breakdown",
                        "High",
                        "Response includes base, discounts, surcharges and taxes",
                    ),
                    (
                        "Rating API is idempotent for repeated quote IDs",
                        "Medium",
                        "Repeated request returns the same premium",
                    ),
                    (
                        "Rating API handles 200 concurrent requests",
                        "Medium",
                        "No errors and p95 latency under 800 ms",
                    ),
                    (
                        "Rating API logs request correlation IDs",
                        "Low",
                        "Correlation ID appears in logs and response headers",
                    ),
                    (
                        "Deprecated v1 endpoint returns a sunset header",
                        "Low",
                        "Sunset header is present on v1 responses",
                    ),
                    (
                        "Rating API returns currency with every amount",
                        "Medium",
                        "Each monetary field includes an ISO currency code",
                    ),
                ],
            ),
        },
        "requirements": [
            (
                "Base Rate Calculation",
                "Rating — effective-dated rate tables",
                "Premiums must be calculated with the rate table version effective on the policy start date.",
            ),
            (
                "Base Rate Calculation",
                "Rating — performance budget",
                "Rating requests must complete within 500 ms at the 95th percentile.",
            ),
            (
                "Discounts & Surcharges",
                "Rating — discount precedence and caps",
                "Discounts must stack in configured precedence and respect individual and total caps.",
            ),
            (
                "Discounts & Surcharges",
                "Rating — young driver surcharge",
                "Drivers under 25 receive the surcharge defined in the age band table.",
            ),
            (
                "No-Claims Discount",
                "Rating — NCD progression and step-back",
                "NCD increases one tier per claim-free year and steps back two tiers after an at-fault claim.",
            ),
            (
                "No-Claims Discount",
                "Rating — NCD protection",
                "Policyholders with NCD protection retain their tier after a single at-fault claim.",
            ),
            (
                "Rating API",
                "Rating — API authentication",
                "All rating API requests must present a valid API key.",
            ),
            (
                "Rating API",
                "Rating — itemised premium response",
                "The rating API must return an itemised breakdown of every premium component.",
            ),
            (
                "Rating API",
                "Rating — currency handling",
                "Every monetary amount returned must include its ISO 4217 currency code.",
            ),
        ],
        "defects": [
            ("NCD step-back applied for not-at-fault claims", "Critical", "Open"),
            (
                "Telematics discount exceeds 25% cap when combined with multi-policy",
                "Critical",
                "Fixed",
            ),
            ("Rating API returns 500 for VIN with lowercase letters", "High", "Closed"),
            ("Young driver surcharge uses age at quote instead of effective date", "High", "Open"),
            ("Rate table cache not invalidated after table publish", "High", "New"),
            ("Premium breakdown omits state tax line", "Medium", "Verified"),
            ("p95 rating latency exceeds 500 ms under load", "Medium", "Open"),
            ("Discount precedence ignored for anti-theft discount", "Low", "Closed"),
        ],
    },
    {
        "name": "Customer Self-Service Portal",
        "priority": "Medium",
        "status": "On Track",
        "budget": 280000,
        "region": "Europe",
        "release": "Portal 1.8",
        "modules": {
            "Account & Login": (
                "policyholder",
                [
                    (
                        "Policyholder can register using policy number and date of birth",
                        "High",
                        "Account is created and a verification email is sent",
                    ),
                    (
                        "Account locks after five failed login attempts",
                        "Critical",
                        "Account is locked and an unlock email is sent",
                    ),
                    (
                        "Password reset link expires after 30 minutes",
                        "High",
                        "Expired link shows a request-new-link message",
                    ),
                    (
                        "Two-step verification can be enabled from settings",
                        "Medium",
                        "Verification code is required on next sign-in",
                    ),
                    (
                        "Session times out after 15 minutes of inactivity",
                        "Medium",
                        "User is signed out and returned to login",
                    ),
                    (
                        "Registration rejects mismatched date of birth",
                        "High",
                        "Generic error is shown without revealing which field failed",
                    ),
                    (
                        "Profile email change requires re-verification",
                        "Medium",
                        "New email must be verified before it becomes active",
                    ),
                    (
                        "Accessibility: login form is fully keyboard operable",
                        "Low",
                        "All fields and buttons are reachable by keyboard",
                    ),
                ],
            ),
            "My Policies": (
                "policyholder",
                [
                    (
                        "Dashboard lists all active policies",
                        "High",
                        "Every active policy appears with coverage summary",
                    ),
                    (
                        "Policy documents can be downloaded as PDF",
                        "High",
                        "PDF downloads and opens correctly",
                    ),
                    (
                        "Lapsed policies are shown in a separate section",
                        "Low",
                        "Lapsed policies appear under Past Policies",
                    ),
                    (
                        "Coverage details match the policy schedule",
                        "Critical",
                        "Limits and deductibles match the issued schedule",
                    ),
                    (
                        "Policyholder can request an ID card by email",
                        "Medium",
                        "ID card email is delivered",
                    ),
                    (
                        "Renewal date is highlighted 30 days before expiry",
                        "Low",
                        "Renewal banner appears on the policy card",
                    ),
                    (
                        "Joint policyholders both see the shared policy",
                        "Medium",
                        "Policy is visible to both named insureds",
                    ),
                    (
                        "Portal shows read-only view for cancelled policies",
                        "Low",
                        "Edit actions are hidden for cancelled policies",
                    ),
                ],
            ),
            "Claims Tracking": (
                "policyholder",
                [
                    (
                        "Claim status timeline reflects adjuster updates",
                        "High",
                        "Timeline updates within five minutes of a status change",
                    ),
                    (
                        "Policyholder can upload additional documents to a claim",
                        "High",
                        "Documents attach to the claim and adjuster is notified",
                    ),
                    (
                        "Claim messages thread shows adjuster replies",
                        "Medium",
                        "Replies appear in chronological order",
                    ),
                    (
                        "Settlement amount is shown once approved",
                        "Medium",
                        "Approved amount and deductible are displayed",
                    ),
                    (
                        "Closed claims remain viewable for seven years",
                        "Low",
                        "Closed claim details are accessible",
                    ),
                    (
                        "Push notification is sent on claim status change",
                        "Medium",
                        "Notification arrives on the registered device",
                    ),
                    (
                        "Internal fraud notes are never shown to policyholders",
                        "Critical",
                        "No internal notes appear in the portal",
                    ),
                    (
                        "Claim reference search finds claims by number",
                        "Low",
                        "Search returns the matching claim",
                    ),
                ],
            ),
            "Payments": (
                "policyholder",
                [
                    (
                        "Policyholder can pay an outstanding instalment by card",
                        "Critical",
                        "Payment succeeds and balance updates",
                    ),
                    (
                        "Saved card can be removed from the account",
                        "Medium",
                        "Card is removed and no longer offered at checkout",
                    ),
                    (
                        "Payment history lists all transactions",
                        "Medium",
                        "Each transaction shows date, amount and status",
                    ),
                    (
                        "Failed payment shows a retry option",
                        "High",
                        "Retry button is shown with the failure reason",
                    ),
                    (
                        "Direct debit mandate can be set up online",
                        "High",
                        "Mandate is created and confirmation is shown",
                    ),
                    (
                        "Receipts are emailed after successful payment",
                        "Low",
                        "Receipt email is delivered",
                    ),
                    (
                        "3-D Secure challenge completes within the portal",
                        "High",
                        "Challenge completes and payment is captured",
                    ),
                    (
                        "Payment page shows amount due with currency",
                        "Medium",
                        "Amount and currency are displayed clearly",
                    ),
                ],
            ),
        },
        "requirements": [
            (
                "Account & Login",
                "Portal — secure self-registration",
                "Policyholders register with policy number and date of birth; errors must not reveal which field failed.",
            ),
            (
                "Account & Login",
                "Portal — account lockout and recovery",
                "Accounts lock after five failed attempts and can be recovered by email.",
            ),
            (
                "My Policies",
                "Portal — policy overview and documents",
                "Policyholders can view active policies and download their documents.",
            ),
            (
                "Claims Tracking",
                "Portal — claim status visibility",
                "Claim status changes made by adjusters must be visible in the portal within five minutes.",
            ),
            (
                "Claims Tracking",
                "Portal — internal information isolation",
                "Internal adjuster and fraud notes must never be exposed in the portal.",
            ),
            (
                "Payments",
                "Portal — online instalment payment",
                "Policyholders can pay outstanding instalments by card with 3-D Secure.",
            ),
            (
                "Payments",
                "Portal — direct debit setup",
                "Policyholders can create a direct debit mandate online.",
            ),
            (
                "My Policies",
                "Portal — accessibility conformance",
                "Portal journeys must be operable by keyboard and screen reader.",
            ),
        ],
        "defects": [
            ("Claim timeline shows UTC time instead of local time", "Low", "Closed"),
            ("Saved card removal leaves card selectable until refresh", "Medium", "Fixed"),
            ("Lockout email not sent for accounts with uppercase email", "High", "Open"),
            ("Policy PDF download fails on Safari iOS", "Medium", "New"),
            ("Joint policyholder cannot see shared policy after email change", "High", "Verified"),
            ("Push notification sent twice on claim approval", "Low", "Closed"),
            ("Payment history pagination skips one transaction", "Medium", "Open"),
        ],
    },
    {
        "name": "Payments & Billing Integration",
        "priority": "High",
        "status": "Delayed",
        "budget": 350000,
        "region": "North America",
        "release": "Billing 3.0",
        "modules": {
            "Instalment Plans": (
                "billing specialist",
                [
                    (
                        "Monthly instalment plan splits premium into 12 payments",
                        "High",
                        "Twelve equal instalments are scheduled",
                    ),
                    (
                        "Instalment fee is added per plan configuration",
                        "Medium",
                        "Configured fee appears on each instalment",
                    ),
                    (
                        "Plan change mid-term re-schedules remaining instalments",
                        "High",
                        "Remaining balance is re-spread across new schedule",
                    ),
                    (
                        "First instalment is due at bind",
                        "Critical",
                        "First instalment is collected before issuance",
                    ),
                    (
                        "Endorsement premium change adjusts future instalments",
                        "High",
                        "Future instalments reflect the new premium",
                    ),
                    (
                        "Instalment schedule is visible to the policyholder",
                        "Low",
                        "Schedule shows due dates and amounts",
                    ),
                    (
                        "Annual plan applies pay-in-full discount",
                        "Medium",
                        "Discount is applied to the single payment",
                    ),
                    (
                        "Cancelled policy stops future instalments",
                        "Critical",
                        "No further instalments are collected",
                    ),
                ],
            ),
            "Payment Gateway": (
                "integration client",
                [
                    (
                        "Card payment is captured through the gateway",
                        "Critical",
                        "Gateway returns success and payment is recorded",
                    ),
                    (
                        "Declined card returns a user-friendly reason",
                        "High",
                        "Decline reason is mapped to a clear message",
                    ),
                    (
                        "Gateway timeout is retried once before failing",
                        "High",
                        "One retry occurs and failure is logged if it persists",
                    ),
                    (
                        "Refunds are issued to the original card",
                        "High",
                        "Refund is processed to the original payment method",
                    ),
                    (
                        "Webhook signature is verified before processing",
                        "Critical",
                        "Unsigned webhooks are rejected",
                    ),
                    (
                        "Duplicate webhook events are ignored",
                        "Medium",
                        "Event is processed exactly once",
                    ),
                    (
                        "Gateway credentials rotate without downtime",
                        "Medium",
                        "Payments continue during rotation",
                    ),
                    (
                        "Partial refunds update the policy balance",
                        "Medium",
                        "Balance reflects the partial refund",
                    ),
                ],
            ),
            "Collections & Dunning": (
                "billing specialist",
                [
                    (
                        "Missed instalment triggers reminder after 3 days",
                        "High",
                        "Reminder notice is sent on day 3",
                    ),
                    (
                        "Second missed instalment issues a cancellation warning",
                        "Critical",
                        "Statutory cancellation warning is sent",
                    ),
                    (
                        "Payment after warning clears the dunning status",
                        "High",
                        "Dunning status returns to Current",
                    ),
                    (
                        "Dunning letters follow state-specific notice periods",
                        "Critical",
                        "Notice period matches the state rule",
                    ),
                    (
                        "Collections queue lists overdue accounts by amount",
                        "Medium",
                        "Accounts are sorted by overdue amount",
                    ),
                    (
                        "Agent is notified when a client enters dunning",
                        "Low",
                        "Agent receives a notification",
                    ),
                    (
                        "Write-off requires manager approval",
                        "Medium",
                        "Write-off is pending until approved",
                    ),
                    (
                        "Dunning is suspended during a disputed payment",
                        "Medium",
                        "No dunning notices are sent while disputed",
                    ),
                ],
            ),
            "Reconciliation": (
                "finance analyst",
                [
                    (
                        "Daily settlement file matches gateway totals",
                        "Critical",
                        "Settlement totals equal gateway totals",
                    ),
                    (
                        "Unmatched transactions appear in exception report",
                        "High",
                        "Each unmatched item is listed with reason",
                    ),
                    (
                        "General ledger postings are generated nightly",
                        "High",
                        "GL file is produced with balanced entries",
                    ),
                    (
                        "Currency conversion uses the daily rate table",
                        "Medium",
                        "Converted amounts use the published daily rate",
                    ),
                    (
                        "Chargebacks are posted to the suspense account",
                        "Medium",
                        "Chargeback appears in suspense with reference",
                    ),
                    (
                        "Reconciliation report can be exported to CSV",
                        "Low",
                        "CSV export contains all report rows",
                    ),
                    (
                        "Month-end close locks prior period postings",
                        "High",
                        "Edits to closed period are rejected",
                    ),
                    (
                        "Refunds reconcile against original payments",
                        "Medium",
                        "Refund links to its original payment",
                    ),
                ],
            ),
        },
        "requirements": [
            (
                "Instalment Plans",
                "Billing — instalment scheduling",
                "Premiums can be paid monthly, quarterly or annually with configured fees and discounts.",
            ),
            (
                "Instalment Plans",
                "Billing — mid-term schedule adjustment",
                "Endorsements and plan changes must re-schedule remaining instalments accurately.",
            ),
            (
                "Payment Gateway",
                "Billing — secure webhook processing",
                "Gateway webhooks must be signature-verified and processed exactly once.",
            ),
            (
                "Payment Gateway",
                "Billing — refunds to original method",
                "Refunds must be returned to the original payment method.",
            ),
            (
                "Collections & Dunning",
                "Billing — statutory dunning notices",
                "Missed payments must trigger reminders and cancellation warnings within state-mandated periods.",
            ),
            (
                "Collections & Dunning",
                "Billing — dispute handling",
                "Dunning must pause while a payment dispute is open.",
            ),
            (
                "Reconciliation",
                "Billing — daily settlement reconciliation",
                "Daily gateway settlements must reconcile to recorded payments with exceptions reported.",
            ),
            (
                "Reconciliation",
                "Billing — period close controls",
                "Postings in a closed accounting period cannot be modified.",
            ),
        ],
        "defects": [
            ("Webhook replay processes payment twice after gateway retry", "Critical", "Open"),
            ("Dunning notice period uses calendar days instead of business days", "High", "New"),
            ("Instalment schedule rounding leaves 1-cent residual", "Low", "Closed"),
            ("Exception report omits chargebacks", "Medium", "Fixed"),
            ("Refund to expired card not redirected to fallback method", "High", "Open"),
            ("Month-end close allows posting edits via API", "Critical", "Verified"),
            ("Agent dunning notification missing policy number", "Low", "Closed"),
            ("Currency conversion uses previous day's rate", "Medium", "Open"),
        ],
    },
]

# Runs per project: (name, run_type, days_ago, pass_rate, finished)
RUNS = [
    ("Sprint 38 Regression", "Regression", 27, 0.70, True),
    ("Sprint 39 Regression", "Regression", 20, 0.78, True),
    ("Release Candidate Smoke", "Smoke", 13, 0.86, True),
    ("Sprint 40 Regression", "Regression", 6, 0.90, True),
    ("Sprint 41 Regression", "Regression", 1, 0.93, False),
]
