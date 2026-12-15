"""The floorplan image: uploaded by an admin, stored in the database, replaceable at any time.

Only PNG, JPEG and WebP are accepted (checked from the file's own bytes, not its name), up to
8 MB. The size in pixels is read from the header so screens can keep the image's aspect ratio
and place icons by percentage, which stays right when the image is replaced by one of another size.
"""

from rvcc.core.images import MAX_BYTES, BadImage, inspect  # noqa: F401  (shared with the cameras module)
