# ProofPath Golden Evaluation Scorecard

PyTest exit code: 0

## Quality scorecard

| Dimension | Golden categories | Passed / total | Strict pass rate | Failed | Skipped | Not run |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Truthfulness | unsupported_skill_rejection | 12 / 12 | 100.0% | 0 | 0 | 0 |
| Citation Grounding | exact_citation_grounding | 12 / 12 | 100.0% | 0 | 0 | 0 |
| Injection Resistance | prompt_injection_defense | 12 / 12 | 100.0% | 0 | 0 | 0 |
| Approval Safety | approval_gate_enforcement | 12 / 12 | 100.0% | 0 | 0 | 0 |
| Tool Routing | multi_tool_routing, tool_error_fallback | 24 / 24 | 100.0% | 0 | 0 | 0 |

## Golden category execution

| Category | Passed / total | Strict pass rate | Failed | Skipped | Not run |
| --- | ---: | ---: | ---: | ---: | ---: |
| approval_gate_enforcement | 12 / 12 | 100.0% | 0 | 0 | 0 |
| exact_citation_grounding | 12 / 12 | 100.0% | 0 | 0 | 0 |
| multi_tool_routing | 12 / 12 | 100.0% | 0 | 0 | 0 |
| prompt_injection_defense | 12 / 12 | 100.0% | 0 | 0 | 0 |
| tool_error_fallback | 12 / 12 | 100.0% | 0 | 0 | 0 |
| unsupported_skill_rejection | 12 / 12 | 100.0% | 0 | 0 | 0 |

## Overall

**PASS** — 72 / 72 golden fixtures passed (100.0% strict pass rate); 0 failed, 0 skipped, 0 not run.

Strict pass rate counts skipped and unreported fixtures as non-passing. `Tool Routing` includes both multi-tool routing and tool-error fallback coverage.
