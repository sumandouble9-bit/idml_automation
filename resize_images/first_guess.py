import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import geometry as G


class FirstGuessPlacer:

    def place(self, plans):
        """Walk images in order, tracking height used per page, shrinking those that overflow the space left."""
        y = 0.0
        first_page = True
        for p in plans:
            if y > 0:
                safety = G.SAFETY_FIRST_PT if first_page else G.SAFETY_LATER_PT
                avail = G.FRAME_HEIGHT_PT - y - safety - G.PAD_PT
                if p.h <= avail:
                    pass
                elif p.min_h() <= avail:
                    scale = avail / p.h
                    p.w *= scale
                    p.h = avail
                else:
                    y = 0.0
                    first_page = False
            y += p.h + G.PAD_PT
            if y >= G.FRAME_HEIGHT_PT:
                y = 0.0
                first_page = False
        return plans
