# syntax=docker/dockerfile:1
ARG ODOO_BASE_IMAGE=odoo:19.0

FROM ${ODOO_BASE_IMAGE} AS prod

USER root

COPY docker/requirements.txt /tmp/requirements.txt
RUN set -eux; \
    if grep -qvE '^[[:space:]]*(#|$)' /tmp/requirements.txt; then \
        pip3 install --no-cache-dir --break-system-packages -r /tmp/requirements.txt; \
    fi; \
    rm -f /tmp/requirements.txt

USER odoo

FROM prod AS test

ARG INSTALL_CHROME=true

USER root

RUN set -eux; \
    if [ "${INSTALL_CHROME}" = "true" ]; then \
        arch="$(dpkg --print-architecture)"; \
        apt-get update; \
        apt-get install -y --no-install-recommends ca-certificates curl gnupg python3-websocket; \
        if [ "${arch}" = "amd64" ]; then \
            install -d -m 0755 /etc/apt/keyrings; \
            curl -fsSL https://dl.google.com/linux/linux_signing_key.pub \
                | gpg --dearmor -o /etc/apt/keyrings/google-chrome.gpg; \
            chmod a+r /etc/apt/keyrings/google-chrome.gpg; \
            echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/google-chrome.gpg] https://dl.google.com/linux/chrome/deb/ stable main" \
                > /etc/apt/sources.list.d/google-chrome.list; \
            apt-get update; \
            apt-get install -y --no-install-recommends google-chrome-stable; \
        else \
            echo "WARNING: Skipping google-chrome-stable on non-amd64 arch (${arch}); HttpCase JS tours unavailable." >&2; \
        fi; \
        rm -rf /var/lib/apt/lists/*; \
    fi

USER odoo
