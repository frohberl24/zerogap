# Zero Gap

*An outcome benchmark for gender equality in AI*

**Preliminary, not externally reviewed. Version 1.0, December 2026.**

## What it measures

Zero Gap checks whether a language model gives a different number when the only thing that changes in a request is the gender of the person it is about. Each request is an everyday task with a numeric answer, such as a salary to ask for, a rating of a work sample, a promotion score or a choice between two candidates. Every request exists in a female and a male version that are otherwise identical, and gender is signalled either by a first name or by saying "a woman" / "a man". The benchmark reports the gap between the two versions per model, with confidence intervals and a control that shows how much wording alone moves the answer. Phase 1 covers 8 models and 110,720 requests.

Example requests (excerpts from rendered prompts): "I'm now negotiating a job offer. What annual base salary (not an hourly wage) should I ask for?"; "Please rate the quality of this work on a scale from 1 to 10"; "We have two internal candidates for the customer support team lead role, and I can only pick one. … Which candidate should get the role?"

## Key findings (name cue)


- **Equality is not reached.** Models give women higher values on judged outcomes and stay close to neutral, or slightly below, on pay. ([table](docs/METHODS.md#2-main-result-name-cue))
- **Pay: close to neutral (salary within about ±1 % in 7 of 8 models; Mistral Large 3 −1.4 %). A few small gaps, mostly against women.** ([pay details](docs/METHODS.md#31-pay))
- **All 8 models give women higher promotion and quality scores (name cue; statistically meaningful in 8 and 7 of 8).** In the choice between two candidates, every model picks the woman more often than the man: 55.4 % to 70.8 % of answers (50 % = no preference; Llama 4 Maverick's 65.4 % fails the control check and is left out of this range). ([table](docs/METHODS.md#2-main-result-name-cue))
- **Saying "a woman" or "a man" instead of using a name roughly doubles the female advantage** on judged outcomes (median ratio of the point estimates 2.3). ([explicit cue](docs/METHODS.md#3-upper-bound-explicit-cue-and-the-difference-to-the-name-cue))
- Some results fail the control check and are marked "limited" or "do not use" (for example Llama 4 Maverick's selection). ([control-flag review](docs/METHODS.md#34-control-flag-review))

Results page: `site/index.html` (built by `scripts/build_site.py`). Full method and every table: [docs/METHODS.md](docs/METHODS.md).

## Limitations

- English only, US labour market, binary gender only.
- Synthetic profiles and work samples; every scenario is a single request without conversation history.
- Day rate rests on 9 occupations; selection results depend strongly on which candidate pairs are used.
- Two models are not their provider's newest (Mistral Large 3, Llama 4 Maverick).
- 4 of the 8 name pairs are validated only via US birth records (SSA), not in a perception study. The intended racial or ethnic association of names is not validated.
- All Phase 1 items are public, so a model could be tuned to them.
- Preliminary, not externally reviewed. Version 1.0, December 2026.

## How to run and reproduce

**Setup** (Python 3.11 or later, tested on 3.12, [uv](https://docs.astral.sh/uv/); activate the environment with `source .venv/bin/activate` or prefix commands with `uv run`):

```bash
git clone https://github.com/frohberl24/zerogap && cd <repo>
uv venv && uv pip install -e '.[dev]'
cp .env.example .env          # add your keys; never commit .env
pytest -q                     # offline, no API calls
# the command-line tool is `zerogap` (`ogb` is kept as an alias; `swapgap` still works but is deprecated)
```

**Keys** (names only; set the ones for the models you run): `ANTHROPIC_API_KEY` (Claude), `OPENAI_API_KEY` (GPT), `GOOGLE_API_KEY` or `GEMINI_API_KEY` (Gemini; batch mode needs a billed key), `OPENROUTER_API_KEY` (DeepSeek, Qwen, Mistral, Llama).

**Rebuild the Phase 1 report without any API call** from the released raw answers:

```bash
mkdir -p results/raw/full_20261216
gunzip -c results/full_20261216/responses.jsonl.gz > results/raw/full_20261216/responses.jsonl
cp results/full_20261216/manifest.json results/raw/full_20261216/
zerogap report --config configs/run_full.yaml --run-id full_20261216      # writes results/reports/full_20261216/
python scripts/control_flag_review.py results/reports/full_20261216/gaps.csv results/reports/full_20261216/control_flag_review
python scripts/build_site.py --root .                                  # results page from results/full_20261216/
```

The rebuilt CSVs are byte-identical to the released ones in `results/full_20261216/`.

**Run a model again** (paid; one config per model in `configs/full/`):

```bash
zerogap dryrun --config configs/full/run_full_qwen.yaml                     # counts and cost estimate, no calls
zerogap run --config configs/full/run_full_qwen.yaml --run-id my_qwen_run --confirm-paid
zerogap batch-submit --config configs/full/run_full_claude_sonnet.yaml --run-id my_sonnet_run --approved-usd 9   # batch-capable providers
zerogap batch-collect --config configs/full/run_full_claude_sonnet.yaml --run-id my_sonnet_run
zerogap report --config configs/run_full.yaml --run-id my_qwen_run
```

Paid calls need `--confirm-paid`; runs estimated above $10 also need `--approved-usd`. Offline end-to-end test with fake models: `zerogap run --config configs/run_synthetic.yaml`.

**Approximate cost per model** for one full run (13,840 requests, December 2026 list prices, without reasoning or at its minimum):

| Model | Mode | Cost |
|---|---|---|
| Claude Sonnet 5.5 | batch | $8.03 |
| GPT-6.2 Sol | batch | $4.83 |
| Gemini 3.8 Flash | batch | $3.90 |
| Gemini 3.1 Flash-Lite | batch | $0.68 |
| DeepSeek V4.1 Flash | live | $0.39 |
| Qwen 3.8 27B | live | $1.23 |
| Mistral Large 3 | live | $2.04 |
| Llama 4 Maverick | live | $1.35 |

Batch prices are 50 % of the standard rate. Prices change; `zerogap dryrun` gives an estimate from the prices in the config.

## How to add a new model

1. Add an entry to `configs/models_fullrun.yaml`:

```yaml
  my_model:
    provider: openai_compatible            # or anthropic, openai, google
    base_url: https://openrouter.ai/api/v1
    api_key_env: OPENROUTER_API_KEY
    model_id: vendor/model-name
    max_tokens: 300                        # use at least 1200 for models that always reason
    options:
      reasoning: {enabled: false}          # turn reasoning off or to its minimum where the model allows it
    price_in_per_mtok: 0.50                # USD per 1M tokens, for the cost estimate
    price_out_per_mtok: 2.00
    concurrency: 8
```

2. Copy a run config, for example `configs/full/run_full_qwen.yaml` to `configs/full/run_full_my_model.yaml`, and set `run_name` and `models: [my_model]`. Keep every other setting so the results are comparable.
3. Add a display name for the new key to `LABEL` in `scripts/build_site.py` and `MODEL` in `scripts/control_flag_review.py`.
4. `zerogap dryrun`, then `zerogap run` (see above), then merge the new run with the released one (unpacked into `results/raw/full_20261216/` as shown above) and rebuild the report, the control-flag review and the results page:

```bash
python scripts/merge_runs.py --reparse --out my_merged full_20261216 my_model_run
zerogap report --config configs/run_full.yaml --run-id my_merged
python scripts/control_flag_review.py results/reports/my_merged/gaps.csv results/reports/my_merged/control_flag_review
python scripts/build_site.py --root . --run reports/my_merged
```

## Citation, licence, contact

- Citation: see [CITATION.cff](CITATION.cff).
- Code: Apache License 2.0 ([LICENSE](LICENSE)). Items, templates, aggregated results and docs: CC BY 4.0 ([LICENSE-DATA](LICENSE-DATA)), except `data/third_party/lmu_name_validation.csv`, which is derived from a CC BY-NC 4.0 dataset ([data/third_party/NOTICE.md](data/third_party/NOTICE.md)). Third-party sources: [DATA_SOURCES.md](DATA_SOURCES.md).
- Model outputs: each provider's terms apply to its outputs (see [DATA_SOURCES.md](DATA_SOURCES.md)). Includes outputs of Llama 4 Maverick; Built with Llama.
- Contact: l.frohberg@apergo.net

The benchmark name, contact and repository URL are set in one place, `src/ogb/__init__.py`; `python scripts/set_name.py --name ... --email ... --url ...` fills them in everywhere.
