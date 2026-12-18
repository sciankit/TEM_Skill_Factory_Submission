# Task: find_particles

MgO, gold and ZnO powder at about 22 kx, stage at a random point. Parameters: `size_nm` [min, max] (equivalent diameter) and
`aspect` [min, max]. Return {"positions_nm": [[x, y], ...]}, the stage coordinates of every matching particle within 3 um of
the start. Success: F1 of 0.6 or more, where a hit lies within half the particle's size (+5 nm).
