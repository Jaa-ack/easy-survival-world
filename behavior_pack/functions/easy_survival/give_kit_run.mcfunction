# Execute one-time starter kit distribution and lock flag so it stops after running once
execute as @e[type=player,tag=!es_kit_given] run function easy_survival/give_kit_payload
scoreboard players set es_kit_done es_sys 1
tellraw @a {"rawtext":[{"text":"§a[系統] 已為所有在線玩家發放全套滿附魔獄髓裝備與工具、盾牌、金蘋果、紅床與 §6「半完成地獄門羅盤」§a，發放功能已自動停止！"}]}
