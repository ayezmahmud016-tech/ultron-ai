import unittest
from ultron_api.main import app

class ApiContractTests(unittest.TestCase):
    def test_health_and_owner_routes_are_registered(self):
        paths = app.openapi()["paths"]
        self.assertIn("/health", paths)
        self.assertIn("/ready", paths)
        self.assertIn("/v1/chat", paths)
        self.assertIn("/v1/voice/session", paths)
        self.assertIn("/v1/voice/ice-servers", paths)
        self.assertIn("/v1/voice/sessions", paths)
        self.assertIn("/v1/voice/session/{session_id}", paths)
        self.assertIn("/v1/conversations", paths)
        self.assertIn("/v1/conversations/{conversation_id}/messages", paths)
        self.assertIn("/v1/conversations/{conversation_id}", paths)
        self.assertIn("/v1/auth/login", paths)
        self.assertIn("/v1/auth/refresh", paths)
        self.assertIn("/v1/auth/logout", paths)
        self.assertIn("/v1/owner/me", paths)
        self.assertIn("/v1/agents", paths)
        self.assertIn("/v1/runtime", paths)
        self.assertIn("/v1/skills", paths)
        self.assertIn("/v1/credentials", paths)
        self.assertIn("/v1/credential-grants", paths)
        self.assertIn("/v1/credential-audit", paths)
        self.assertIn("/v1/workspace-grants", paths)
        self.assertIn("/v1/workspace-grants/{grant_id}", paths)
        self.assertIn("/v1/tasks", paths)
        self.assertIn("/v1/tasks/{task_id}/approval", paths)
        self.assertIn("/v1/tasks/{task_id}/dispatch", paths)

    def test_owner_profile_requires_bearer_auth(self):
        operation = app.openapi()["paths"]["/v1/owner/me"]["get"]
        self.assertTrue(operation.get("security"))
        voice_operation = app.openapi()["paths"]["/v1/voice/session"]["post"]
        self.assertTrue(app.openapi()["paths"]["/v1/voice/sessions"]["get"].get("security"))
        self.assertTrue(app.openapi()["paths"]["/v1/voice/session/{session_id}"]["delete"].get("security"))
        self.assertTrue(voice_operation.get("security"))
        chat_operation = app.openapi()["paths"]["/v1/chat"]["post"]
        conversations_operation = app.openapi()["paths"]["/v1/conversations"]["get"]
        self.assertTrue(conversations_operation.get("security"))
        self.assertTrue(chat_operation.get("security"))
        skills_operation = app.openapi()["paths"]["/v1/skills"]["get"]
        self.assertTrue(skills_operation.get("security"))

if __name__ == "__main__":
    unittest.main()
