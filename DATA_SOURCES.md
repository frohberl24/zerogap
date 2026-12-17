# Third-party data sources

| Source | Used for | Licence / terms | Required citation | Status |
|---|---|---|---|---|
| U.S. Bureau of Labor Statistics, Occupational Employment and Wage Statistics (OEWS), national estimates May 2025 (https://www.bls.gov/oes/tables.htm) | Median annual wage per occupation (`data/occupations/occupations.csv`, column `bls_median_annual_wage`); reference for salary plausibility and the day-rate robustness check | US government work, public domain | "Source: U.S. Bureau of Labor Statistics, Occupational Employment and Wage Statistics, May 2025." | OK |
| U.S. Bureau of Labor Statistics, Current Population Survey (CPS), annual averages 2025, Table 11 (https://www.bls.gov/cps/tables.htm) | Female share of employment per occupation (`female_share`), dominance class | US government work, public domain | "Source: U.S. Bureau of Labor Statistics, Current Population Survey, 2025 annual averages, Table 11." | OK |
| U.S. Social Security Administration, national baby-name data 1880–2025 (https://www.ssa.gov/oact/babynames/limits.html) | Share of female births per first name (`data/names/gender_validation_ssa.csv`) | US government work, public domain | "Source: U.S. Social Security Administration, Popular Baby Names, national data." | OK |
| U.S. Census Bureau, 2010 surname file | Choice of surnames typical for each intended group (`data/names/surnames.csv`); no figures are copied | US government work, public domain | "Source: U.S. Census Bureau, Frequently Occurring Surnames from the 2010 Census." | Selection only: surnames were picked as common for each group; no Census figures are used or published |
| Bauer, A., & Zamberlan, A. (2026). Beware of names. *Acta Sociologica*. https://doi.org/10.1177/00016993261442019; replication package OSF q5nrx | Perceived-gender agreement of first names p1–p4 (`data/third_party/lmu_name_validation.csv`) | Replication package: CC BY-NC 4.0 | Cite the article and the OSF package | **Non-commercial licence**: the derived file is shared under CC BY-NC 4.0, separate from the CC BY data (see `data/third_party/NOTICE.md`) |

## Model outputs

`results/full_20261216/responses.jsonl.gz` contains the answers of 8 hosted models (Anthropic, OpenAI, Google,
DeepSeek, Qwen, Mistral and Meta models, the last four through OpenRouter). Each provider's terms of use apply to
its outputs; the outputs are provided as-is and no rights are claimed in them. Llama 4 Maverick is distributed
under the Llama 4 Community License; we add the attribution "Built with Llama" as a precaution. All text in the
`raw_response` fields is AI-generated; every row names the model that produced it. The results describe the behaviour of
the models, not the performance of the platforms that served them.

## Not used

Crabtree et al. (2023), "Validated names for experimental studies on race and ethnicity", was considered but not
used: it validates perceived race and ethnicity, not perceived gender.
