# Replace Overworld Half-Portal compass with New Nether Portal (Stronghold) compass + Fortress & Bastion compasses
clear @s lodestone_compass
execute at @s run structure load "easy_survival:compass_sh_portal" ~ ~0.2 ~ 0_degrees none true false
execute at @s run structure load "easy_survival:compass_fortress" ~ ~0.2 ~ 0_degrees none true false
execute at @s run structure load "easy_survival:compass_bastion" ~ ~0.2 ~ 0_degrees none true false
execute at @s run tp @e[type=item,r=2] @s
tag @s add es_nether_compasses
scoreboard players reset @s es_nether_timer
tellraw @s {"rawtext":[{"text":"§d[輕鬆生存世界] 歡迎來到地獄！§r\n§f你原有的羅盤已更新為 §d「新地獄門羅盤（通往終界要塞）」§f，並額外獲得 §c「地獄堡壘羅盤」§f 與 §e「豬布林堡壘羅盤」§f！\n§7提示：收集材料後，循紫色羅盤點燃新地獄門即可傳送進終界要塞！"}]}
