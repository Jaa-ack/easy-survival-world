# Optional host backup: give kit ONLY to late-joining players who have not received it yet
execute as @e[type=player,tag=!es_kit_given] run function easy_survival/give_kit_payload
tellraw @s {"rawtext":[{"text":"§a[系統] 已檢查並補發初始裝備給尚未領取的在線玩家（已領取者不會重複獲得）。"}]}
