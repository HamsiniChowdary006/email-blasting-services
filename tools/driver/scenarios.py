from collections.abc import Callable

from tools.driver.browser import DriverSession
from tools.driver.scenarios_access import f01_login, f10_admin_suspend
from tools.driver.scenarios_flow import f02_template, f03_upload
from tools.driver.scenarios_ops import (
    f06_unsubscribe,
    f07_suppression,
    f08_pause_resume,
    f09_needs_review,
)
from tools.driver.scenarios_schedule import (
    f04_review_schedule,
    f05_monitor,
    f15_cap_rollover,
)

Scenario = Callable[[DriverSession], None]

FEATURE_IDS = (
    "F-01",
    "F-02",
    "F-03",
    "F-04",
    "F-15",
    "F-05",
    "F-06",
    "F-07",
    "F-08",
    "F-09",
    "F-10",
)

SCENARIOS: dict[str, Scenario] = {
    "F-01": f01_login,
    "F-02": f02_template,
    "F-03": f03_upload,
    "F-04": f04_review_schedule,
    "F-15": f15_cap_rollover,
    "F-05": f05_monitor,
    "F-06": f06_unsubscribe,
    "F-07": f07_suppression,
    "F-08": f08_pause_resume,
    "F-09": f09_needs_review,
    "F-10": f10_admin_suspend,
}
