# Optional host backup: reapply all 5 permanent buffs (e.g., if someone drank milk)
execute as @e[type=player] run function easy_survival/apply_buffs
tellraw @a {"rawtext":[{"text":"§b[系統] 已為所有在線玩家重新套用 5 種常駐祝福效果！"}]}
