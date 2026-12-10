import unittest
from datetime import datetime, timedelta

from solution import (InventoryUnavailable, Image, naive_select_for_deletion,
                      select_for_deletion)

NOW = datetime(2026, 12, 10, 3, 0)
CLUSTERS = {"prod-eu", "prod-us"}


def make_images(count: int, days_between_pushes: int = 5) -> list[Image]:
    """``count`` images, newest pushed 1 day ago, older ones further back."""
    images = []
    for index in range(count):
        age = timedelta(days=1 + index * days_between_pushes)
        images.append(Image(f"sha256:{index:04d}", f"v{count - index}", NOW - age))
    return images


def digests(images: list[Image]) -> set[str]:
    return {image.digest for image in images}


class ReproduceProblem(unittest.TestCase):
    def test_image_running_in_production_is_deleted(self):
        images = make_images(20)
        # Production still runs the image pushed 61 days ago; it is not
        # among the 10 newest, so the age rule deletes it.
        running_image = images[12]
        self.assertGreater(NOW - running_image.pushed_at, timedelta(days=30))
        doomed = naive_select_for_deletion(images, NOW)
        self.assertIn(running_image.digest, digests(doomed))


class FixSelectForDeletion(unittest.TestCase):
    def test_image_running_in_any_cluster_is_kept(self):
        images = make_images(20)
        running = {"prod-eu": {images[0].digest}, "prod-us": {images[12].digest}}
        doomed = select_for_deletion(images, NOW, running, CLUSTERS, [images[12].digest])
        self.assertNotIn(images[12].digest, digests(doomed))

    def test_recent_releases_stay_available_for_rollback(self):
        images = make_images(20)
        history = [images[17].digest, images[15].digest, images[14].digest,
                   images[13].digest, images[12].digest]
        running = {"prod-eu": {images[12].digest}, "prod-us": {images[12].digest}}
        doomed = digests(select_for_deletion(images, NOW, running, CLUSTERS, history))
        for kept in history[-4:]:
            self.assertNotIn(kept, doomed)
        # The fifth-newest release is beyond the rollback depth.
        self.assertIn(images[17].digest, doomed)

    def test_unprotected_old_images_are_still_deleted(self):
        images = make_images(20)
        running = {"prod-eu": set(), "prod-us": set()}
        doomed = select_for_deletion(images, NOW, running, CLUSTERS, [])
        self.assertEqual(digests(doomed), digests(naive_select_for_deletion(images, NOW)))

    def test_missing_cluster_inventory_deletes_nothing(self):
        images = make_images(20)
        with self.assertRaises(InventoryUnavailable):
            select_for_deletion(images, NOW, {"prod-eu": set()}, CLUSTERS, [])

    def test_no_inventory_at_all_deletes_nothing(self):
        with self.assertRaises(InventoryUnavailable):
            select_for_deletion(make_images(20), NOW, None, CLUSTERS, [])

    def test_newest_images_are_kept_even_when_old(self):
        images = make_images(8, days_between_pushes=40)
        running = {"prod-eu": set(), "prod-us": set()}
        self.assertEqual(select_for_deletion(images, NOW, running, CLUSTERS, []), [])


if __name__ == "__main__":
    unittest.main()
