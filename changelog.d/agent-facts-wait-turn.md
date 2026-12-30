- **A fact record waits for a busy service (tools; no schema change).** A call refused because the service is busy is made
  again after a wait, one such call at a time, where it was given up before and left the record incomplete. When the
  service refuses to the last, the calls behind it are not waited for again, and the record says which calls failed.
