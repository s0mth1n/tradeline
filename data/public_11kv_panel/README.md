# Public 11 kV switchgear data

Everything in this folder comes from real public documents, fetched 8 December 2026:

- **spec.txt** - requirements transcribed from *Specification for Indoor Medium/High Voltage
  (1 kV to 33 kV) AC Switchgear and Control Gear*, Transnet Projects specification TPD:007-MVSWITCHSPEC,
  published as Annexure K of a public tender on the South African National Treasury eTender portal:
  https://publishedetenders.blob.core.windows.net/publishedetenderscontainer/81242/ANNEXURE%20K.pdf
  The numbers (11 kV, 1250 A, 95 kV, 31.5 kA, IP4X, 50 Hz) are the spec's own, from the numbered clauses
  in section 7 and from Appendix 1 "Schedule of Requirements" (Berth 102 substation, 11 kV). They are
  rewritten into this suite's numbered "shall be at least" form so the strict reader parses them; the
  section reference is kept on each line. This is a transcription, not a quotation.

- **catalog/abb_unisafe_12kv.txt** - ratings transcribed from ABB's *UniSafe 2.0 Technical Guide*
  (public catalogue), section 1.3 "General electrical characteristics", 12 kV column, and the degrees of
  protection in section 4:
  https://www.tamco.co.th/filesdirectserver/itp1/z_itp_021120245y0w/CatalogABBz-z718259809293.pdf
  The catalogue lists ranges and options; where it does, this file picks the standard 12 kV / 31.5 kA /
  1250 A variant and says so. Values are the catalogue's own.

What this demo shows: the compliance and product-discovery specialists running on real public documents
instead of the synthetic demo packages. No bids, history or evidence records are included here - those
stay synthetic in data/switchgear and data/chillers, and are labeled as such.

Run it:

    python bench/public_data.py

One real result worth knowing: the 12 kV UniSafe panel's lightning impulse withstand (75 kV) is below the
spec's 95 kV insulation level, so the suite reports a deviation. ABB's 17.5 kV variant (95 kV) would pass;
the suite only knows what the supplied datasheet states.
