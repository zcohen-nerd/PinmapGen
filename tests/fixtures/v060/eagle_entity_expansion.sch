<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE eagle [<!ENTITY a 'AAAAAAAAAAAAAAAAAAAA'><!ENTITY b '&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;'><!ENTITY c '&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;'><!ENTITY d '&c;&c;&c;&c;&c;&c;&c;&c;&c;&c;'><!ENTITY e '&d;&d;&d;&d;&d;&d;&d;&d;&d;&d;'><!ENTITY f '&e;&e;&e;&e;&e;&e;&e;&e;&e;&e;'>]>
<eagle version="9.6.2"><drawing><schematic>
<parts><part name="U1" library="mcu" deviceset="RP2040" device=""/><part name="U10" library="x" deviceset="Y" device=""/></parts>

<sheets><sheet><nets><net name="&f;" class="0"><segment><pinref part="U1" gate="G$1" pin="GPIO2"/></segment></net></nets></sheet></sheets>
</schematic></drawing></eagle>
