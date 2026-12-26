# Misinformation & Deepfake Detection: Gateway + LangGraph

The gateway receives a claim or an image. If it was checked before, the saved verdict comes
back from Redis in milliseconds. If it is new, LangGraph runs the AI checks and the verdict is saved.

## Try it

Needs Python 3.11 or newer.

    pip install -r requirements.txt
    python run_demo.py

The demo uses real Redis if it is running (`docker run -p 6379:6379 redis:7`), otherwise a
stand-in. The AI services are still stubs, so the **demo verdict is fake**.

## How one request travels

    User
     |  POST /api/v1/verify   {"text": "...", "image_b64": "..."}
     v
    Gateway: request ID -> rate limit -> make hashes -> look in Redis
     |                                                     |
     |  found (HIT)  <-------------------------------------+
     |  return the saved verdict, LangGraph does not run   |
     |                                                     v
     |                                          not found (MISS)
     |                                          LangGraph runs the AI checks
     +---- return the new verdict <------------ save the verdict in Redis

The response header `X-Cache` says `HIT` or `MISS`.

## Where to read the code (in this order)

| File | What it does |
|---|---|
| `gateway/app/api/verify.py` | The whole flow in 5 numbered steps. **Start here** |
| `gateway/app/cache/clean_text.py` | Makes "FREE  Fuel!!" and "free fuel" the same |
| `gateway/app/cache/image_look.py` | pHash, and the check for edited images |
| `gateway/app/cache/content.py` | Turns a request into Redis keys |
| `gateway/app/cache/rules.py` | What is saved, for how long, and when it is reused |
| `gateway/app/cache/verdict_cache.py` | Finds and saves verdicts in Redis |
| `gateway/app/orchestrator_client.py` | Calls LangGraph |
| `orchestrator/graph.py` | The LangGraph routing between the three AI services |

## The rules

| Situation | Result |
|---|---|
| Same text (after cleaning) or same image file | HIT |
| Compressed copy (same pHash), saved verdict is a warning such as "fake" | HIT |
| Compressed copy, saved verdict is not a warning (e.g. "authentic") | MISS, check again |
| Same pHash, but part of the image was edited | MISS, check again |
| Same image with a different caption | MISS, check again |
| Redis is down | MISS, the user still gets an answer |

Verdicts are kept 24 hours, or 1 hour if confidence is below 0.6 or there is no verdict.
Failed checks are never saved.

## Using your own images

Create these folders and put images in them: `dataset/fake`, `dataset/authentic`, `dataset/digital_art`. The folder name is the
verdict. `python run_demo.py` then tests them. To load them into real Redis for good:

    cd gateway
    python load_dataset.py            # run again after any change in the folder
    python load_dataset.py --clear    # remove them

- This does not train the AI. Redis only recognises these images and compressed copies of them.
- Compressed copies of `authentic` images are checked again on purpose.
- Get permission before adding photos of people, and do not upload them to a public GitHub repo.
- An image sent together with a text claim is a new question, so it goes to LangGraph.
- After changing `CACHE_VERSION`, load the dataset again.

## Words

- **Hash**: a short code for exact content. One changed letter gives a different code.
- **pHash**: a 64-bit code for how an image looks. It usually survives compression.
- **HIT / MISS**: found / not found in Redis.

## Connecting the real AI services

Each service is a separate FastAPI app. Set its address before starting the Orchestrator. A service
without an address stays a stub, so the team can connect them one at a time.

| Service | Address setting (example) | Time limit |
|---|---|---|
| Image Forensics | `IMAGE_FORENSICS_URL=http://localhost:8002/analyze` | 20 s |
| Claim Verification (NLI) | `CLAIM_VERIFICATION_URL=http://localhost:8003/verify` | 15 s |
| Provenance Tracing | `PROVENANCE_TRACING_URL=http://localhost:8004/trace` | 8 s |

Ports 8000 (gateway) and 8001 (Orchestrator) are taken. Change a limit with, for example,
`PROVENANCE_TRACING_TIMEOUT_SECONDS=5`.

**Every service receives** a POST with `{"text": "..." or null, "image_b64": "..." or null}` and the header
`X-Correlation-ID`, and **must return** a JSON object with `"status": "ok"` plus its own results.

- Image Forensics also returns the text it read with Tesseract: `"ocr_text": "FREE FUEL"` (or null).
- Claim Verification gets the user text and OCR text joined in `text`, and each part with its source in
  `text_segments`: `[{"source": "user_input", "text": "..."}, {"source": "ocr", "text": "..."}]`.
- If a service is slow or fails, the answer has `"status": "partial"` and a `notice` to show the user.

The combined verdict is not built yet. Once it is, the final answer must look like this:

    {"results": {"claim_verification": {"status": "ok"}},
     "verdict": {"label": "misleading", "confidence": 0.91}}

- Warning labels: fake, false, misleading, manipulated, ai_generated, digital_art.
- **Without `verdict`, compressed copies never match**, and answers are kept only 1 hour.

## Run the servers yourself (two terminals, plus Redis)

    uvicorn orchestrator.demo:create_demo_app --factory --port 8001
    cd gateway && uvicorn app.main:app --port 8000

Then open http://localhost:8000/docs. For the real orchestrator without the fake verdict, use
`orchestrator.app:create_app`. Settings: `REDIS_URL`, `ORCHESTRATOR_URL`, `CACHE_VERSION`
(change it after a model update) and `CACHE_TTL_SECONDS`.

## Tests

    python -m pytest                      # LangGraph + both services together
    cd gateway && python -m pytest        # gateway and cache

## Known limits

- The pHash must match exactly: in our check 87 of 90 compressed or resized copies matched.
- A reworded claim counts as new.
- The edit check (`EDIT_LIMIT` in `image_look.py`) was set using 15 images. Compressed and resized
  copies changed by at most 0.81. Of 15 small edits that kept the same pHash, 14 changed by 1.0
  or more, so a limit of 0.9 catches them; 1 was missed. Test more images, especially face swaps.
- Very large files (about 20 MB) can take longer than 100 ms.
- If many people send the same NEW item at the same moment, each one runs the AI check.
