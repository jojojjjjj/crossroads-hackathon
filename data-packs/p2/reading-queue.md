# Original-reading queue

Candidate pack `0.2.0-rc.1`, compared with base `0.1.0`. The catalog cutoff is 2026-11-21.

Candidates are new catalog-only entries. Each selection is a question for original reading. A cited seed passage supports only the seed method.

Round-robin by reviewed branch coverage, then direct paper citation, an existing reviewed seed assertion, longest matching title phrase, inference before training-only focus, operation named in the main title, an inference or resource signal in the title, number of matches and stable paper ID. Each branch uses distinct candidates and seed methods.

## 1. TraceLab: Characterizing Coding Agent Workloads for LLM Serving

评估与负载 · catalog_only · [Candidate original](<https://arxiv.org/abs/2606.30560>) · [OpenAlex metadata](<https://openalex.org/W7166707533>)

The candidate title names 'characterizing coding agent workloads'. Compare it with the operation documented in 'BurstGPT: A Real-world Workload Dataset to Optimize LLM Serving Systems'. This branch has 5 reviewed papers. The local citation record also provides a paper-level link for the comparison.

Compare with `arxiv:2401.17644#burst-trace`. [Verified seed passage, v5](<https://arxiv.org/html/2401.17644v5#S3.SS1>)

OpenAlex records `arxiv:2606.30560` → `arxiv:2401.17644`. [Citation source](<https://openalex.org/W7166707533>)

Locate the origin of the arrival trace and the joint input/output length distribution. Is end-to-end tail latency measured under the replayed load?

## 2. Grouped query attention supported with graph-based query clustering

共同基础 · catalog_only · [Candidate original](<https://doi.org/10.1016/j.knosys.2026.115311>) · [OpenAlex metadata](<https://openalex.org/W7122573510>)

The candidate title names 'grouped query attention'. Compare it with the operation documented in 'GQA: Training Generalized Multi-Query Transformer Models from Multi-Head Checkpoints'. This branch has 8 reviewed papers. The local citation record also provides a paper-level link for the comparison.

Compare with `arxiv:2305.13245#grouped-query-attention`. [Verified seed passage, v3](<https://arxiv.org/html/2305.13245v3#S2.SS2>)

OpenAlex records `openalex:W7122573510` → `arxiv:2305.13245`. [Citation source](<https://openalex.org/W7122573510>)

Record the numbers of query heads and KV heads, the checkpoint conversion or training budget, and whether quality was compared at matched inference cost.

## 3. INT-FlashAttention: Enabling Flash Attention for INT8 Quantization

注意力内核 · catalog_only · [Candidate original](<https://arxiv.org/abs/2409.16997>) · [OpenAlex metadata](<https://openalex.org/W4403800317>)

The candidate title names 'flash attention'. Compare it with the operation documented in 'FlashAttention: Fast and Memory-Efficient Exact Attention with IO-Awareness'. This branch has 11 reviewed papers. The local citation record also provides a paper-level link for the comparison.

Compare with `arxiv:2205.14135#tiled-exact-attention`. [Verified seed passage, v2](<https://arxiv.org/html/2205.14135v2#S3.SS1>)

OpenAlex records `arxiv:2409.16997` → `arxiv:2205.14135`. [Citation source](<https://openalex.org/W4403800317>)

Find the tiling or memory-access change. Are outputs checked against dense attention, and which GPU, sequence length, precision and phase generated the speedup?

## 4. Trinity: Disaggregating Vector Search from Prefill-Decode Disaggregation in LLM Serving

在线服务调度 · catalog_only · [Candidate original](<https://arxiv.org/abs/2512.02281>) · [OpenAlex metadata](<https://openalex.org/W4417004215>)

The candidate title names 'prefill decode'. Compare it with the operation documented in 'DistServe: Disaggregating Prefill and Decoding for Goodput-optimized Large Language Model Serving'. This branch has 25 reviewed papers. The local citation record also provides a paper-level link for the comparison.

Compare with `arxiv:2401.09670#dist-pd`. [Verified seed passage, v3](<https://arxiv.org/html/2401.09670v3#S2.SS3>)

OpenAlex records `arxiv:2512.02281` → `arxiv:2401.09670`. [Citation source](<https://openalex.org/W4417004215>)

Locate the prefill/decode placement and KV-transfer path. Does reported goodput include transfer under stated bandwidth and per-phase latency limits?

## 5. CREST: Effectively Compacting a Datastore For Retrieval-Based Speculative Decoding

投机解码 · catalog_only · [Candidate original](<https://arxiv.org/abs/2408.04678>) · [OpenAlex metadata](<https://openalex.org/W4402385986>)

The candidate title names 'retrieval based speculative'. Compare it with the operation documented in 'REST: Retrieval-Based Speculative Decoding'. This branch has 26 reviewed papers. The local citation record also provides a paper-level link for the comparison.

Compare with `arxiv:2311.08252#rest`. [Verified seed passage, v2](<https://arxiv.org/html/2311.08252v2#S3.SS2.SSS0.Px2>)

OpenAlex records `arxiv:2408.04678` → `arxiv:2311.08252`. [Citation source](<https://openalex.org/W4402385986>)

Identify the draft retrieval corpus and lookup cost. Does end-to-end speed include retrieval and target verification, and how does acceptance change across domains?

## 6. KVzap: Fast, Adaptive, and Faithful KV Cache Pruning

KV缓存与复用 · catalog_only · [Candidate original](<https://arxiv.org/abs/2601.07891>) · [OpenAlex metadata](<https://openalex.org/W7124151267>)

The candidate title names 'kv cache pruning'. Compare it with the operation documented in 'H₂O: Heavy-Hitter Oracle for Efficient Generative Inference of Large Language Models'. This branch has 27 reviewed papers. The local citation record also provides a paper-level link for the comparison.

Compare with `arxiv:2306.14048#heavy-hitter-eviction`. [Verified seed passage, v3](<https://arxiv.org/html/2306.14048v3#S4.SS1>)

OpenAlex records `arxiv:2601.07891` → `arxiv:2306.14048`. [Citation source](<https://openalex.org/W7124151267>)

Check which tokens are evicted, when the importance score is computed and whether retrieval depth and prompt length are independently varied at a fixed budget.

## 7. GAUSS: A Workload-Aware Analytical and Monte-Carlo Simulator for LLM Inference Serving

评估与负载 · catalog_only · [Candidate original](<https://arxiv.org/abs/2610.37989>) · [OpenAlex metadata](<https://openalex.org/W7224935868>)

The candidate title names 'simulator for llm inference'. Compare it with the operation documented in 'Vidur: A Large-Scale Simulation Framework For LLM Inference'. This branch has 5 reviewed papers. The local citation record also provides a paper-level link for the comparison.

Compare with `arxiv:2405.05465#profile-driven-simulation`. [Verified seed passage, v2](<https://arxiv.org/html/2405.05465v2#S4.SS2>)

OpenAlex records `arxiv:2610.37989` → `arxiv:2405.05465`. [Citation source](<https://openalex.org/W7224935868>)

Identify the measured hardware and model used for calibration. Was latency prediction validated on held-out request shapes or arrival rates?

## 8. RAQ-MLA: Role-Aware Quantization for Multi-Head Latent Attention Caches

共同基础 · catalog_only · [Candidate original](<https://arxiv.org/abs/2610.33625>) · [OpenAlex metadata](<https://openalex.org/W7223948876>)

The candidate title names 'multi head latent attention'. Compare it with the operation documented in 'DeepSeek-V2: A Strong, Economical, and Efficient Mixture-of-Experts Language Model'. This branch has 8 reviewed papers. The local citation record also provides a paper-level link for the comparison.

Compare with `arxiv:2405.04434#latent-kv`. [Verified seed passage, v5](<https://arxiv.org/html/2405.04434v5#S2.SS1>)

OpenAlex records `arxiv:2610.33625` → `arxiv:2405.04434`. [Citation source](<https://openalex.org/W7223948876>)

Identify the cached representation and ranks. At matched model size, do reported memory figures include all resident attention state and do speed measurements include decoding?

## 9. HiSparse: Scaling Sparse-Attention Decoding with Hierarchical KV Cache Management

注意力内核 · catalog_only · [Candidate original](<https://arxiv.org/abs/2608.07009>) · [OpenAlex metadata](<https://openalex.org/W7202122961>)

The candidate title names 'hierarchical kv cache management'. Compare it with the operation documented in 'InfiniGen: Efficient Generative Inference of Large Language Models with Dynamic KV Cache Management'. This branch has 11 reviewed papers. The local citation record also provides a paper-level link for the comparison.

Compare with `arxiv:2406.19707#predicted-kv-prefetch`. [Verified seed passage, v1](<https://arxiv.org/html/2406.19707v1#S4.SS3>)

OpenAlex records `arxiv:2608.07009` → `arxiv:2406.19707`. [Citation source](<https://openalex.org/W7202122961>)

Identify which cache entries move between memory tiers and how they are selected. Did timed decoding include transfers and scheduling, and was quality measured at the same resident budget?

## 10. SmartBatchLLM: An efficient adaptive hybrid batching strategy for large language model serving

在线服务调度 · catalog_only · [Candidate original](<https://doi.org/10.1016/j.parco.2026.103216>) · [OpenAlex metadata](<https://openalex.org/W7125712293>)

The candidate title names 'hybrid batching'. Compare it with the operation documented in 'Taming Throughput-Latency Tradeoff in LLM Inference with Sarathi-Serve'. This branch has 25 reviewed papers. The local citation record also provides a paper-level link for the comparison.

Compare with `arxiv:2403.02310#sarathi-stallfree`. [Verified seed passage, v3](<https://arxiv.org/html/2403.02310v3#S4.SS2>)

OpenAlex records `openalex:W7125712293` → `arxiv:2403.02310`. [Citation source](<https://openalex.org/W7125712293>)

Check chunk size, arriving request lengths and how the scheduler accounts for decode stalls. Are TTFT and time per output token reported together under load?

## 11. TreeGraft: Adaptive Multi-Drafter Grafting for Tree-Based Speculative Decoding

投机解码 · catalog_only · [Candidate original](<https://arxiv.org/abs/2608.26112>) · [OpenAlex metadata](<https://openalex.org/W7204578379>)

The candidate title names 'tree based speculative'. Compare it with the operation documented in 'EAGLE-2: Faster Inference of Language Models with Dynamic Draft Trees'. This branch has 26 reviewed papers. The local citation record also provides a paper-level link for the comparison.

Compare with `arxiv:2406.16858#eagle2-tree`. [Verified seed passage, v2](<https://arxiv.org/html/2406.16858v2#S4>)

OpenAlex records `arxiv:2608.26112` → `arxiv:2406.16858`. [Citation source](<https://openalex.org/W7204578379>)

Identify how the draft tree is constructed and bounded. Does the verification cost include rejected branches at the reported batch size?

## 12. Sparse Prefix Caching for Hybrid and Recurrent LLM Serving

KV缓存与复用 · catalog_only · [Candidate original](<https://arxiv.org/abs/2605.05219>) · [OpenAlex metadata](<https://openalex.org/W7160657682>)

The candidate title names 'prefix caching'. Compare it with the operation documented in 'SGLang: Efficient Execution of Structured Language Model Programs'. This branch has 27 reviewed papers. The local citation record also provides a paper-level link for the comparison.

Compare with `arxiv:2312.07104#radix-prefix-reuse`. [Verified seed passage, v2](<https://arxiv.org/html/2312.07104v2#S3>)

OpenAlex records `arxiv:2605.05219` → `arxiv:2312.07104`. [Citation source](<https://openalex.org/W7160657682>)

Locate the cache reuse and invalidation rule. What prefix-hit rate, shared-token lengths, arrival pattern and memory cap were held fixed?

## 13. U-NIAH: Unified RAG and LLM Evaluation for Long Context Needle-in-a-Haystack

评估与负载 · catalog_only · [Candidate original](<https://arxiv.org/abs/2503.00353>) · [OpenAlex metadata](<https://openalex.org/W7117144337>)

The candidate title names 'needle in a haystack'. Compare it with the operation documented in 'RULER: What's the Real Context Size of Your Long-Context Language Models?'. This branch has 5 reviewed papers. The local citation record also provides a paper-level link for the comparison.

Compare with `arxiv:2404.06654#ruler-long-context`. [Verified seed passage, v3](<https://arxiv.org/html/2404.06654v3#S3>)

OpenAlex records `arxiv:2503.00353` → `arxiv:2404.06654`. [Citation source](<https://openalex.org/W7117144337>)

Record the retrieval task, context length, target depth, distractors and score. Does the experiment vary depth separately from length?

## 14. FireQ: Fast INT4-FP8 Kernel and RoPE-aware Quantization for LLM Inference Acceleration

共同基础 · catalog_only · [Candidate original](<https://arxiv.org/abs/2505.20839>) · [OpenAlex metadata](<https://openalex.org/W4416046019>)

The candidate title names 'rope aware quantization'. Compare it with the operation documented in 'KVQuant: Towards 10 Million Context Length LLM Inference with KV Cache Quantization'. This branch has 8 reviewed papers. The local citation record also provides a paper-level link for the comparison.

Compare with `arxiv:2401.18079#pre-rope-key-quantization`. [Verified seed passage, v6](<https://arxiv.org/html/2401.18079v6#S3.SS2>)

OpenAlex records `arxiv:2505.20839` → `arxiv:2401.18079`. [Citation source](<https://openalex.org/W4416046019>)

Locate the tensor being quantized and whether quantization occurs before or after the rotary transform. Is the reported speed for weights, KV state or both?

## 15. Token Sparse Attention: Efficient Long-Context Inference with Interleaved Token Selection

注意力内核 · catalog_only · [Candidate original](<https://arxiv.org/abs/2602.03216>) · [OpenAlex metadata](<https://openalex.org/W7127637749>)

The candidate title names 'sparse attention'. Compare it with the operation documented in 'FlashInfer: Efficient and Customizable Attention Engine for LLM Inference Serving'. This branch has 11 reviewed papers. The local citation record also provides a paper-level link for the comparison.

Compare with `arxiv:2501.01005#blocksparse-kv-layout`. [Verified seed passage, v2](<https://arxiv.org/html/2501.01005v2#S3.SS1>)

OpenAlex records `arxiv:2602.03216` → `arxiv:2501.01005`. [Citation source](<https://openalex.org/W7127637749>)

Identify the granularity of stored and read KV blocks. Check preprocessing, index construction and whether decoding time includes indirection.

## 16. Efficient Interactive LLM Serving with Proxy Model-based Sequence Length Prediction

在线服务调度 · catalog_only · [Candidate original](<https://arxiv.org/abs/2404.08509>) · [OpenAlex metadata](<https://openalex.org/W4394839034>)

The candidate title names 'length prediction'. Compare it with the operation documented in 'S³: Increasing GPU Utilization during Generative Inference for Higher Throughput'. This branch has 25 reviewed papers. The local citation record also provides a paper-level link for the comparison.

Compare with `arxiv:2306.06000#s3-length-admission`. [Verified seed passage, v1](<https://arxiv.org/html/2306.06000v1#S3.p1.1>)

OpenAlex records `arxiv:2404.08509` → `arxiv:2306.06000`. [Citation source](<https://openalex.org/W4394839034>)

Identify what is known about output length at admission. Check the length-error distribution and whether overestimation and underestimation alter tail latency.

## 17. Accelerating LLM Inference with Staged Speculative Decoding

投机解码 · catalog_only · [Candidate original](<https://arxiv.org/abs/2308.04623>) · [OpenAlex metadata](<https://openalex.org/W4385749968>)

The candidate title names 'speculative decoding'. Compare it with the operation documented in 'Fast Inference from Transformers via Speculative Decoding'. This branch has 26 reviewed papers. The local citation record also provides a paper-level link for the comparison.

Compare with `arxiv:2211.17192#leviathan-sampling`. [Verified seed passage, v2](<https://arxiv.org/html/2211.17192v2#S2.SS3>)

OpenAlex records `arxiv:2308.04623` → `arxiv:2211.17192`. [Citation source](<https://openalex.org/W4385749968>)

Read the acceptance and correction rules. Is the target sampling distribution preserved, and are end-to-end timings reported at matched temperature and batch size?

## 18. Output-Aware Rotation for INT2 KV-Cache Quantization

KV缓存与复用 · catalog_only · [Candidate original](<https://arxiv.org/abs/2608.02691>) · [OpenAlex metadata](<https://openalex.org/W7172487307>)

The candidate title names 'kv cache quantization'. Compare it with the operation documented in 'KIVI: A Tuning-Free Asymmetric 2bit Quantization for KV Cache'. This branch has 27 reviewed papers. The local citation record also provides a paper-level link for the comparison.

Compare with `arxiv:2402.02750#asymmetric-quantization`. [Verified seed passage, v2](<https://arxiv.org/html/2402.02750v2#S3.SS3>)

OpenAlex records `arxiv:2608.02691` → `arxiv:2402.02750`. [Citation source](<https://openalex.org/W7172487307>)

Check whether keys, values, scales and high-precision residuals all count toward memory. Are quality and timed decode measured on the same model and lengths?
