import unittest
from cryptography.exceptions import InvalidSignature
from mandate_os.authority import canonical,new_owner_key,sign_draft,verify_draft


class AuthorityPrimitiveTests(unittest.TestCase):
    def test_canonical_order(self):
        self.assertEqual(canonical({'a':1,'b':'0.05'}),canonical({'b':'0.05','a':1}))

    def test_valid(self):
        k=new_owner_key(); p={'owner':'OWNER','limit':'0.05'}
        verify_draft(k.public_key(),p,sign_draft(k,p))

    def test_modified(self):
        k=new_owner_key(); p={'limit':'0.05'}; s=sign_draft(k,p)
        with self.assertRaises(InvalidSignature): verify_draft(k.public_key(),{'limit':'0.50'},s)

    def test_wrong_key(self):
        k=new_owner_key(); p={'limit':'0.05'}
        with self.assertRaises(InvalidSignature): verify_draft(new_owner_key().public_key(),p,sign_draft(k,p))


if __name__=='__main__': unittest.main()
