# Session monitoring

Keep a bounded rolling sample in page memory instead of transmitting
a second analytics stream. Store mode, status, method, elapsed time and
HTTP result. Leave the latest correlation ID in the existing trace panel.
Clear both on reset. Do not infer server uptime from browser measurements.
