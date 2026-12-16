# Example BRD: Order Refund & Credit Control (`order_refund`)

- **Status:** `READY_FOR_FREEZE_REVIEW`
- **Target Unit:** `order_refund`
- **Raw Post-BPMN Sources:** `docs/00_raw_inputs/order_refund_to_be.md`

## 1. Executive Summary

Standardize post-delivery refund approvals above the frontline threshold so Finance retains pre-payout sign-off while resolving eligible customer claims within 2 business days.

## 2. Business Problem & Context

- **`BP-order_refund-01`:** Frontline staff currently process high-value refunds manually over email without audit trails (`docs/00_raw_inputs/order_refund_to_be.md:14`), causing 4.2% duplicate payouts per quarter.

## 3. Current State vs. Target To-Be State

| Dimension | Current State | Target To-Be State | Identified Gap |
| --- | --- | --- | --- |
| Threshold Control | Informal verbal approval | Dual-tier approval above threshold `BR-order_refund-002` | Need deterministic threshold gate & audit trail |
| Reversal Handling | Offline spreadsheet tracking | Linked credit reversal referencing settled payment | Missing reverse state transition & operator alert |

## 4. Stakeholders

| Role | Interest | Decision Authority | Key Expectation / Requirement |
| --- | --- | --- | --- |
| Finance Controller | High | Final approver above threshold | Zero unapproved disbursements; full audit trace |
| Customer Operations Lead | High | Frontline operator | Clear rejection reason and customer notification |

## 5. Business Objectives & Success Measures

| ID | Objective (SMART) | Baseline | Target Measure | Verification Method |
| --- | --- | --- | --- | --- |
| `BO-order_refund-01` | Eliminate duplicate or unauthorized refund payouts | 4.2% exception rate | 0% unauthorized payouts above threshold | Golden fixture & negative security AC audit |

## 6. Business Scope & Constraints

- **In Scope:** Settled B2B/B2C order refunds within 30 calendar days of settlement.
- **Out of Scope:** External payment gateway settlement clearing (owned by PSP).
- **Assumptions:** `[Assumption]` Standard fiscal calendar applies for approval SLA calculation.

## 7. High-Level Business Requirements & Rules

- **`BREQ-order_refund-01` (`-> BO-order_refund-01`):** Support refund request submission, tiered approval routing, and settlement reversal confirmation.
- **`BR-order_refund-001`:** Refunds exceeding the invoice settled balance must be rejected.
- **`BR-order_refund-002`:** Refund amounts strictly greater than `$500` equivalent require Finance Controller sign-off prior to disbursement.

## 8. Qualitative Cost-Benefit

- **Cost Drivers:** Short operator onboarding on two-step approval queue.
- **Benefits & Priority:** Eliminates duplicate payout leakage (`P0` compliance priority).

## 9. Operational Risks (`RISK-*`)

| ID | Risk Description | Likelihood | Impact | Business Mitigation | Owner Role |
| --- | --- | --- | --- | --- | --- |
| `RISK-order_refund-01` | Approval bottleneck during peak sales periods | Medium | Medium | Delegate acting approver role during scheduled leave | Finance Controller |

## 10. Open Questions

- No open questions remaining; ready for `docs/02_specs/order_refund/` specification and `ac_contract.json` lock.
