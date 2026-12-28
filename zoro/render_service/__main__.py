"""python -m zoro.render_service --config C:\SceneRender\render_service.json [--new-token | --check]"""

import sys

from zoro.render_service.service import main

sys.exit(main())
