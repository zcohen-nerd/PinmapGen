<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE eagle SYSTEM "eagle.dtd">
<eagle version="9.6.2"><drawing><schematic>
<parts><part name="U1" library="mcu" deviceset="RP2040" device=""/></parts>
<modules><module name="PSU" prefix="" dx="30" dy="20"><ports/><parts><part name="U7" library="m" deviceset="LDO" device=""/></parts><sheets><sheet><nets><net name="VIN" class="0"><segment><pinref part="U7" gate="G$1" pin="IN"/></segment></net></nets></sheet></sheets></module></modules>
<sheets><sheet>
<nets>
<net name="LED" class="0"><segment><pinref part="U1" gate="G$1" pin="GPIO2"/></segment></net>
<net name="BTN" class="0"><segment><pinref part="U1" gate="G$1" pin="GPIO3"/></segment></net>
</nets></sheet></sheets>
</schematic></drawing></eagle>
