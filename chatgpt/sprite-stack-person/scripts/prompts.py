"""Image instructions adapted from the original Claude skill."""
SIZE = '1024x1536'

KEEP = "Keep the art style, the outfit, hair, colors and proportions of IMAGE 1 exactly. Plain, even lighting, no ground, no shadow. "

HIDDEN = (" This is a BACK view: we see the back of the head and the back of the clothes. "
          "Anything held in front of the chest is hidden behind the body: do not draw hands that the body hides.")

OUTLINE = """You are given three images.
IMAGE 1 is the CHARACTER reference, seen from the FRONT. We will see this character from BEHIND, so draw its back: the back of the head and hair, the back of the clothes, the heels. Because we look from behind, everything on the character's own right side now appears on the OTHER side of the picture; IMAGE 3 shows exactly where every part goes. Copy this character exactly: identical hairstyle and hair color, outfit, colors, body proportions and build, accessories and anything it carries, and the same art style and rendering quality.
IMAGE 2 is only a POSE reference: a featureless jointed artist's mannequin seen from behind. Take ONLY the body pose and the limb positions from it. Copy nothing else from it: not its grey/blue/red colors, not its ball joints, not its plastic surface, not its stick-like proportions, and NOT its size or position in the picture. On the mannequin, the BLUE limbs are the character's own LEFT arm and leg, and the RED limbs are the character's own RIGHT arm and leg. Grey objects on the mannequin are only stand-ins for items the character holds.
IMAGE 3 is the exact OUTLINE (black silhouette on white) that the finished figure must fill. Draw the character so that its outer silhouette matches this black shape as exactly as possible: the same position in the picture, the same overall height (the top of the head or hat and the soles of the feet at the same heights), the same width, the same head size and position, the same shoulder line, the same arm and leg positions, and the same shape and side of the hair, hat, horns and anything carried. Nothing of the figure may stick out of the black shape, and the black shape must be filled completely. Do not copy its black color: the figure has its own colors from IMAGE 1.
Task: draw the character from IMAGE 1 seen from behind, in the pose of IMAGE 2, filling exactly the outline of IMAGE 3.
{pose}
{note}
Plain, even lighting, no ground, no shadow. Output a single full-body character, fully transparent background, no text, no frame, no mannequin."""
