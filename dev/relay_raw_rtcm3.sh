#!/bin/bash
pkill str2str
str2str -msg 1004,1005,1006,1012,1019,1020,1077,1087,1097,1117,1127,1044,1045,1046,1230,1033 -in ntrip://dilatancy:K5AtBHL6Kg@ntrip.go.gnss.go.jp:2101/TSK200JPN#rtcm3 -out tcpsvr://:30001#rtcm3 -out file:///home/itoys/work/data/mod-rtcm3/tsk/TSK200JPN_S_%Y%n0000_01D_01S_MO.rtcm3#rtcm3 &
str2str -msg 1004,1005,1006,1012,1019,1020,1077,1087,1097,1117,1127,1044,1045,1046,1230,1033 -in ntrip://dilatancy:K5AtBHL6Kg@ntrip.go.gnss.go.jp:2101/AVLN00NZL#rtcm3 -out tcpsvr://:30003#rtcm3 -out file:///home/itoys/work/data/mod-rtcm3/nzl/AVLN00JPN_S_%Y%n0000_01D_01S_MO.rtcm3#rtcm3 &
str2str -msg 1004,1005,1006,1012,1019,1020,1077,1087,1097,1117,1127,1044,1045,1046,1230,1033 -in ntrip://dilatancy:K5AtBHL6Kg@ntrip.go.gnss.go.jp:2101/PAEK00NZL#rtcm3 -out tcpsvr://:30004#rtcm3 -out file:///home/itoys/work/data/mod-rtcm3/nzl/PAEK00JPN_S_%Y%n0000_01D_01S_MO.rtcm3#rtcm3 &
str2str -msg 1004,1005,1006,1012,1019,1020,1077,1087,1097,1117,1127,1044,1045,1046,1230,1033 -in ntrip://dilatancy:K5AtBHL6Kg@ntrip.go.gnss.go.jp:2101/ISHI00JPN#rtcm3 -out tcpsvr://:30002#rtcm3 -out file:///home/itoys/work/data/mod-rtcm3/tsk/ISHI00JPN_S_%Y%n0000_01D_01S_MO.rtcm3#rtcm3 &

pkill mstr2str
mstr2str -p 36.1055 140.087 70.0901 -sta 1 -msg 1004,1005,1006,1012,1019,1020,1077,1087,1097,1117,1127,1044,1045,1046,1230,1033 -in tcpcli://localhost:30001#rtcm3 -out tcpsvr://:40001#rtcm3 -corr /home/itoys/work/data/mod-rtcm3/tsk/TSK2_el3_az3_ex1_d10_mhm_stacked.bin -corrint 3600 -out file:///home/itoys/work/data/mod-rtcm3/tsk/TSK200JPN_S_%Y%n0000_01D_01S_MO_mod.rtcm3#rtcm3 &
mstr2str -px -4787504.5046 424507.0535 -4178895.4240 -sta 1 -msg 1004,1005,1006,1012,1019,1020,1077,1087,1097,1117,1127,1044,1045,1046,1230,1033 -in tcpcli://localhost:30003#rtcm3 -out tcpsvr://:40003#rtcm3 -corr /home/itoys/work/data/mod-rtcm3/nzl/AVLN_el3_az3_ex1_d10_mhm_stacked.bin -corrint 3600 -out file:///home/itoys/work/data/mod-rtcm3/nzl/AVLN00JPN_S_%Y%n0000_01D_01S_MO_mod.rtcm3#rtcm3 &
