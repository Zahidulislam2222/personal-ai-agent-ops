# Legal Readiness (US and EU)

> This page is an engineering assessment to help an operator ask the right questions. It is not legal
> advice and does not claim compliance with any law. Applicability depends on who uses the agent, whose
> data it touches and for what purpose.

## Who is responsible

The agent is used by one business owner for personal productivity and for finding clients. For the
personal data of contacts (names, emails, messages), **the owner is the controller**. Model providers,
app connectors and hosting act as processors or independent services under their own terms.

## European Union

| Law | When it applies here | What the operator must do |
|---|---|---|
| GDPR (Regulation (EU) 2016/679) | Processing personal data of people in the EU in a business context, including B2B prospects. The household exemption does not cover business use | Have a lawful basis (often legitimate interests for B2B outreach, with a documented balancing test); tell prospects where their data came from (Art. 14) when it was not collected from them; honour objections to direct marketing at once (Art. 21); keep a record of processing; use processors under Art. 28 terms; assess transfers to US providers (Chapter V) |
| ePrivacy rules on electronic marketing (Directive 2002/58/EC, national laws) | Unsolicited marketing emails or messages to people in the EU | Rules for B2B email differ by country; some require prior consent. Check the recipient's country before automated outreach |
| EU AI Act (Regulation (EU) 2024/1689) | The owner is a deployer of a general-purpose AI system. Transparency duties in Art. 50 apply from 2 August 2026 | The agent talks only to its owner, who knows it is AI. Review whether Art. 50 duties apply to specific outputs; keep a human in the loop for messages sent to other people |

## United States

| Law | When it applies here | What the operator must do |
|---|---|---|
| CAN-SPAM Act | Any commercial email to US recipients, including B2B | Accurate sender and subject, identify the message as an advertisement where required, include a valid postal address, offer an opt-out and honour it within 10 business days |
| TCPA | Calls or text messages to US numbers | Do not use the agent for automated calls or texts without the required consent |
| FTC Act, Section 5 | Claims made to customers | No deceptive claims, including about AI capabilities |
| State privacy laws (for example California CCPA/CPRA) | Only above the statutory thresholds (revenue, volume of consumers' data, or data selling) | A single-owner agency below the thresholds is typically out of scope; reassess as the business grows |

## Platform terms

| Platform | Point to respect |
|---|---|
| OpenAI | Plan usage through the official ChatGPT sign-in only; follow the usage policies |
| OpenRouter and model hosts | Provider terms and data policies per model |
| Telegram | Bot terms; no unsolicited bulk messaging |
| Slack | API terms; the agent acts as the owner |
| LinkedIn, Facebook and similar sites | The lead finder only opens search pages in the owner's own signed-in browser and reads them at a person's pace; it never posts, applies, messages, likes or follows, and it skips a site that shows a check or a block |

## Operator checklist before using the agent for outreach

1. Write down the purpose and lawful basis for prospect data.
2. Keep a suppression (do-not-contact) list and check it before every send.
3. Review every outgoing message; the agent asks before sending, so keep that on.
4. Include sender identity, postal address and an opt-out in commercial emails.
5. Record where each prospect's data came from.
6. Delete prospect data that is no longer needed.

## Sources

- GDPR: https://eur-lex.europa.eu/eli/reg/2016/679/oj
- ePrivacy Directive: https://eur-lex.europa.eu/eli/dir/2002/58/oj
- EU AI Act: https://eur-lex.europa.eu/eli/reg/2024/1689/oj
- EDPB guidance for small businesses: https://www.edpb.europa.eu/sme_en
- CAN-SPAM compliance guide (FTC): https://www.ftc.gov/business-guidance/resources/can-spam-act-compliance-guide-business
