# The mailbox for facts and private copies of papers

Curating a paper again, when SCALE's schema or a model improves, needs the paper or the facts it states. SCALE does not
collect original papers: catal-commons is public and holds only what was derived from them, and the graph explorer sends
none. With this mailbox set up, the explorer offers to send a paper's **facts**, once they are made, to the maintainers.

    the contributor's browser  ->  this mailbox  <-  the maintainers' computer
      the facts, after a GitHub      a private         asks every few minutes, checks and
      sign-in and a press            bucket            files each record, then empties it

`POST /papers`, which takes a PDF and its page text, stays for papers sent another way with their contributor's agreement;
no page of SCALE uses it.

Neither side can reach the other: the page is static, and the computer may sit behind a campus network. No VPN, no
open port and no campus password is involved.

- **Never public.** No address of the mailbox returns a paper without the key. Nothing of it is committed.
- **Open access only, at first.** `ACCEPT` is `open` unless set: the mailbox reads the DOI's Crossref record itself and
  refuses a paper with no Creative Commons licence. A contributor's agreement does not cover a publisher's rights, so
  set it to `any` only once your library or counsel says you may receive the others.
- **The GitHub token.** The page sends the contribution's token once, so that the mailbox knows the login; the mailbox
  asks GitHub who it is and neither stores nor logs it.
- **What is kept**: the PDF, its page text, DOI, title, year, authors, journal, licence, digests, the login, and the
  words agreed to with the time.

## Facts instead of the paper

`POST /facts` takes a fact record (`tools/factrecord.py`: what a source states, in short facts of the record's own words) and
the few pictures it lists as kept, each a one-page PDF. The paper does not come with it.

- **Any licence for the record**, which is written in words of its own and stays as private as a paper here; **the pictures only where a paper would be taken**: they
  are the publisher's, so without an open licence, and with `ACCEPT` at `open`, they are left out and the answer says how many.
- **Checked twice.** The mailbox compares each picture with the digest in the record; the computer that collects it does so
  again and keeps no picture of more than one page, so that a paper cannot come in under a picture's name.
- **A mailbox deployed earlier** does not know `/facts`; `GET /` says `facts: true` when it does. Deploy it again
  (`npx wrangler deploy`) before a page sends any.

## Setting it up (done by a person)

With a Cloudflare account and [wrangler](https://developers.cloudflare.com/workers/wrangler/); R2 storage has to be turned
on in the account first (it may ask for a payment method, whatever is used):

```bash
cd service/source-mailbox
npx wrangler r2 bucket create scale-source-mailbox
npx wrangler deploy
npx wrangler secret put MAILBOX_KEY            # a long random key: openssl rand -hex 32
```

Then set `window.SCALE_MAILBOX_URL` in `site/config.js` to the worker's URL, by a pull request. Empty, nothing is asked
and no paper leaves the page.

## On the computer that keeps the papers

```bash
export SCALE_MAILBOX_URL=https://scale-source-mailbox.<account>.workers.dev
export SCALE_MAILBOX_KEY_FILE=~/.config/scale/mailbox-key      # the same key, chmod 600
export SCALE_WEB_ARCHIVE=~/scale-papers                        # private, outside any repository, backed up
cd service && python -m scaleweb.mailbox --watch 300
```

[`scaleweb/mailbox.py`](../scaleweb/mailbox.py) files each paper in the archive that `--recurate` reads
([`scaleweb/archive.py`](../scaleweb/archive.py)) and lists them in `index.csv` (DOI, title, year, authors, journal,
folder, and whether the paper or its facts are kept), to match them to an index of the literature. `--forget FOLDER --by LOGIN` deletes a copy whose contributor asks.
A second copy elsewhere (a cluster's project folder) is a copy of that folder, `rsync -a`.

### Turning kept papers into facts

```bash
scale source start --pdf ~/scale-papers/KEY/paper.pdf --doi DOI --out PAPER_FOLDER
scale source map PAPER_FOLDER
python -m scale.factrecord run PAPER_FOLDER --model MODEL --figure-model VISION_MODEL
python -m scaleweb.mailbox --facts KEY --from PAPER_FOLDER                    # keep the record beside the paper
python -m scaleweb.mailbox --facts KEY --from PAPER_FOLDER --drop-paper       # and delete the paper: this cannot be undone
```

The paper is deleted only when the record was made from this very PDF, is marked complete, has every picture it lists, and
was made with the supporting information when the kept text has any. "Complete" says that no step failed, not that nothing
was missed: read `not_captured` in the record first. A backup of the folder keeps its own copy of the paper.
