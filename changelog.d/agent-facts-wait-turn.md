- **A fact record waits for a busy service (tools; no schema change).** A call still refused as busy after the client's own
  retries is made again after longer waits, one such call at a time for each model, so that a busy hour no longer leaves the
  record incomplete. A model that refuses to the last is not waited for again until it answers a call, the waiting has a
  limit, and the record lists the failed calls. An overload reported inside a streamed answer counts as busy too.
