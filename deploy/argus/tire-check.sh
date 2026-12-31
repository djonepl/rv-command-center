# RVCC: does the OneControl gateway pass on tire data? For the Terminal on Argus (Home Assistant), NOT Osiris.
# Only reads and prints. It sends nothing to the gateway, the tire monitor or the RV, and changes no setting.
# First turn on debug logging for OneControl and wait 15 minutes, see docs/TPMS.md.
#   sh tire-check.sh             reads the live log
#   sh tire-check.sh file.log    reads a downloaded log
(
log=${1:-}
hide() { sed -E 's/([0-9A-Fa-f]{2}[:_-]){5}[0-9A-Fa-f]{2}/<MAC>/g'; }
C=/config; [ -d "$C/.storage" ] || C=/homeassistant
echo "== 1 tire devices, entities or Bluetooth names Home Assistant knows (none is normal)"
grep -rhoiE '"[^"]*(tire|tpms)[^"]*"' "$C/.storage/core.device_registry" "$C/.storage/core.entity_registry" \
  "$C/.storage/core.config_entries" "$C"/.storage/bluetooth.* 2>/dev/null | sort | uniq -c | hide | head -40
echo "== 2 messages from the gateway"
if [ -n "$log" ]; then cat "$log"; else ha core logs --lines 200000 || ha core logs; fi | awk '
  /CAN RX raw/ { can++ }
  /DATA_READ frame received: / {
    f = $0; sub(/.*DATA_READ frame received: /, "", f); sub(/[^0-9a-f].*$/, "", f)
    if (length(f) < 2) next
    match($0, /[0-9][0-9]:[0-9][0-9]:[0-9][0-9]/); at = substr($0, RSTART, 8)
    t = substr(f, 1, 2); n[t]++; total++
    if (first == "") first = at
    last = at
    # What OneControl 1.0.62 already understands: only counted, except the device list (02).
    if (t != "02" && index(" 01 03 04 05 06 07 08 09 0a 0b 0c 0d 0e 0f 10 1a 1b 1c 20 ", " " t " ")) next
    if (!((t, f) in seen) && kept[t] < 25) { seen[t, f] = 1; kept[t]++; line[++lines] = t " " at " " f }
  }
  END {
    printf "messages: %d, from %s to %s, other format: %d\n", total, first, last, can
    if (!total) print "NONE FOUND: is debug logging for OneControl on? If it is, turn it off, and run this with the log that downloads."
    for (t in n) printf "type %s: %d\n", t, n[t]
    print "== 3 device list (02) and message types OneControl does not know"
    for (i = 1; i <= lines; i++) print line[i]
  }' | hide
echo "== done"
)
