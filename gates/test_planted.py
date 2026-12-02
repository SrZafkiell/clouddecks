"""Planted for the test of the self-test jobs: one failing test and one unused import."""
import os
import unittest


class PlantedTest(unittest.TestCase):
    def test_planted_failure(self):
        self.fail("planted: the Python tests job must fail")
