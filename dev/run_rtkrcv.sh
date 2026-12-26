# !/bin/bash
pkill rtkrcv
rtkrcv -nc -o rtkconf/rtk_dd_kine_bISHI_rTSK2_mod.conf &
rtkrcv -nc -o rtkconf/rtk_dd_kine_bISHI_rTSK2_raw.conf &
rtkrcv -nc -o rtkconf/rtk_dd_kine_bPAEK_rAVLN_mod.conf &
rtkrcv -nc -o rtkconf/rtk_dd_kine_bPAEK_rAVLN_raw.conf &
rtkrcv -nc -o rtkconf/rtk_ppp_kine_bAVLN_rAVLN_mod.conf &
rtkrcv -nc -o rtkconf/rtk_ppp_kine_bAVLN_rAVLN_raw.conf &
rtkrcv -nc -o rtkconf/rtk_ppp_kine_bTSK2_rTSK2_mod.conf &
rtkrcv -nc -o rtkconf/rtk_ppp_kine_bTSK2_rTSK2_raw.conf &

rtkrcv -nc -o rtkconf/rtk_dd_kine_bISHI_rTSK2_G_mod.conf &
rtkrcv -nc -o rtkconf/rtk_dd_kine_bISHI_rTSK2_G_raw.conf &
rtkrcv -nc -o rtkconf/rtk_dd_kine_bPAEK_rAVLN_G_mod.conf &
rtkrcv -nc -o rtkconf/rtk_dd_kine_bPAEK_rAVLN_G_raw.conf &
