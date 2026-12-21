# Build only after s3-image-manifest.json records the resolved RepoDigest.
ARG BASE_REPO_DIGEST
FROM ${BASE_REPO_DIGEST}

ARG BASE_REPO_DIGEST
ARG WORKER_CLI_SPEC=@openai/codex@0.155.1
LABEL org.apps_lab.t019.base_repo_digest="${BASE_REPO_DIGEST}" \
      org.apps_lab.t019.worker_cli="${WORKER_CLI_SPEC}"
RUN test "$WORKER_CLI_SPEC" = '@openai/codex@0.155.1' \
    && apt-get update \
    && apt-get install -y --no-install-recommends python3 ca-certificates \
    && npm install --global --ignore-scripts "$WORKER_CLI_SPEC" \
    && rm -rf /var/lib/apt/lists/* /root/.npm \
    && ! command -v git \
    && command -v codex
COPY bridge.py /opt/s3/bridge.py
RUN printf '#!/bin/sh\nexec python3 /opt/s3/bridge.py --code-search "$@"\n' > /usr/local/bin/s3-code-search \
    && chmod 755 /usr/local/bin/s3-code-search

USER 1000:1000
WORKDIR /workspace
ENTRYPOINT ["python3", "/opt/s3/bridge.py"]
