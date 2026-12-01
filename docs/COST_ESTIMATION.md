# Pilot cost estimation

Planning snapshot — 2026-11-30. These figures are examples rather than purchase quotes. Confirm currency, region, taxes, capacity and offer availability when approving a budget.

| Option | Illustrative monthly infrastructure | Basis |
| --- | ---: | --- |
| Selected Hetzner pilot in Germany or Finland | €8.99 before storage, taxes, domain and mail | CX33 €8.49 plus €0.50 IPv4. Optional VM snapshots via the backup product add about €1.70/month at 20% of server price. An independent encrypted database backup is still required. [Server price adjustment](https://docs.hetzner.com/general/infrastructure-and-availability/price-adjustment/) · [IPv4](https://docs.hetzner.com/cloud/servers/primary-ips/overview/) · [Backup billing](https://docs.hetzner.com/cloud/billing/faq/) |
| Render managed services | About $44/month starting floor | Four $7 small services for frontend proxy, API, worker and beat, plus $6 PostgreSQL and $10 persistent Key Value. 512 MiB service instances are planning floors. Budget a larger worker for document and audio processing after measurement. Excludes bandwidth, storage, email and any workspace charges. [Render pricing](https://render.com/pricing) |
| Railway usage-based | About $36/month in the example | Assume 2.4 GB average RAM × $10, 0.5 average vCPU × $20, 10 GB volume × $0.15 and 10 GB egress × $0.05. Plan subscription is credited against usage on eligible plans. Real residency, volumes and CPU may differ. [Railway resource rates](https://docs.railway.com/pricing) |
| Shared private Cloudflare R2 Standard storage | $0–$1/month at starter volumes | Example 5 GB live data plus 5 GB ciphertext backups with conservative request counts fits the published Standard storage allowance if the account has capacity left. Above the allowance, model $0.015/GB-month and operation charges. Review the region and account-wide limits for the chosen deployment. [R2 pricing](https://developers.cloudflare.com/r2/pricing/) |

Reserve a separate allowance for transactional email, DNS and domain registration, monitor retention, operator time, and backup recovery traffic. Measure disk growth, VM CPU and memory headroom, worker backlog and database utilization in staging before final sizing. A managed database and broker trade higher fixed cost for patching and recovery support. Move there when uptime, recovery time, data residency or team capacity require it.

## Hosted AI cost model

Local mode incurs USD 0 in provider charges. Compute and storage still apply. For an approved hosted feature:

```text
generation USD = input_tokens / 1,000,000 × input_rate
               + output_tokens / 1,000,000 × output_rate
total USD      = generation + embedding + speech + transcription + retries
```

Illustrative accounting only, using assumed rates of $0.50 per million input and $2 per million output tokens. A 24,000-input and 6,000-output-token interview would cost approximately $0.024 in generation before other calls. Two hundred such interviews would be $4.80. Real model pricing can include reasoning, caching, audio and request classes. Choose model-specific worst-case reservations before enabling production traffic, set a monthly app cap and per-user daily caps, and enforce a separate provider-side ceiling. Review actual invoices against reported counts. [Usage controls](OPERATIONS_RUNBOOK.md#hosted-ai-controls)
