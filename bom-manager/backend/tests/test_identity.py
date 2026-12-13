import pytest
from app.services.identity.manufacturer_parser import ManufacturerParser
from app.services.identity.manufacturer_canonicalizer import ManufacturerCanonicalizer
from app.services.identity.part_classifier import PartClassifier
from app.services.identity.resolver import IdentityResolver
from app.services.identity.models import ResolvedPartIdentity

# Mock DB for Resolver Tests
class MockAsyncResult:
    def __init__(self, obj):
        self.obj = obj
    def scalar_one_or_none(self):
        return self.obj

class MockDB:
    def __init__(self, mapping=None):
        self.mapping = mapping
    async def execute(self, query):
        # Very simple mock just returning the provided mapping
        return MockAsyncResult(self.mapping)


class TestManufacturerParser:
    
    def test_single_manufacturer(self):
        assert ManufacturerParser.parse("Texas Instruments") == ["Texas Instruments"]
        
    def test_multiple_manufacturers(self):
        assert ManufacturerParser.parse("Analog Devices, Maxim") == ["Analog Devices", "Maxim"]
        
    def test_parentheses_containing_commas(self):
        # Commas inside parens should NOT split
        res = ManufacturerParser.parse("YAGEO CORP(TAIWAN, REPUBLIC OF CHINA),VISHAY")
        assert res == ["YAGEO CORP(TAIWAN, REPUBLIC OF CHINA)", "VISHAY"]
        
    def test_nested_parentheses(self):
        res = ManufacturerParser.parse("MFR(SUB(A, B)), OTHER")
        assert res == ["MFR(SUB(A, B))", "OTHER"]
        
    def test_leading_comma(self):
        assert ManufacturerParser.parse(",HELLERMANN(INDIA)") == ["HELLERMANN(INDIA)"]
        
    def test_trailing_comma(self):
        assert ManufacturerParser.parse("VISHAY,") == ["VISHAY"]
        
    def test_whitespace_and_empty(self):
        assert ManufacturerParser.parse("  ,  ") == []
        assert ManufacturerParser.parse("") == []
        assert ManufacturerParser.parse(None) == []


class TestManufacturerCanonicalizer:
    
    def test_confirmed_alias(self):
        res = ManufacturerCanonicalizer.canonicalize("ON Semiconductor (Motorola)")
        assert res.mapping_status == "CONFIRMED_ALIAS"
        assert res.canonical_name == "ON Semiconductor / onsemi"
        
    def test_possible_alias(self):
        res = ManufacturerCanonicalizer.canonicalize("FERRENTI SEMICODUCTOR(ZETEX)")
        assert res.mapping_status == "POSSIBLE_ALIAS"
        
    def test_distinct_manufacturer(self):
        res = ManufacturerCanonicalizer.canonicalize("Unknown New Corp")
        assert res.mapping_status == "DISTINCT"
        assert res.canonical_name == "Unknown New Corp"


class TestPartClassifier:
    
    def test_numeric_ipn(self):
        assert PartClassifier.classify("120214406") == "IPN"
        assert PartClassifier.classify("186007419") == "IPN"
        
    def test_alphanumeric_mpn(self):
        assert PartClassifier.classify("LM339PT") == "MPN"
        assert PartClassifier.classify("OP177-123-MIL") == "MPN"
        assert PartClassifier.classify("SN74HC00N") == "MPN"
        
    def test_ambiguous(self):
        assert PartClassifier.classify("123") == "AMBIGUOUS" # Too short for IPN, doesn't match MPN pattern
        
    def test_missing(self):
        assert PartClassifier.classify(None) == "MISSING"
        assert PartClassifier.classify("   ") == "MISSING"


class TestIdentityResolverAndLookupEligibility:

    @pytest.mark.asyncio
    async def test_verified_mpn_allowed(self):
        db = MockDB()
        identity = await IdentityResolver.resolve("LM339PT", "Texas Instruments", db)
        
        assert identity.resolution_status == "RESOLVED"
        assert identity.part_number_type == "MPN"
        assert identity.manufacturer_canonical == "Texas Instruments"
        
        assert IdentityResolver.can_lookup_lifecycle(identity) is True

    @pytest.mark.asyncio
    async def test_ipn_without_mapping_blocked(self):
        db = MockDB(mapping=None)
        identity = await IdentityResolver.resolve("120214406", "HELLERMANN(INDIA)", db)
        
        assert identity.resolution_status == "REQUIRES_MPN_MAPPING"
        assert identity.part_number_type == "IPN"
        
        assert IdentityResolver.can_lookup_lifecycle(identity) is False

    @pytest.mark.asyncio
    async def test_ipn_with_unverified_mapping_blocked(self):
        class DummyMapping:
            verification_status = "DRAFT"
            manufacturer_part_number = "BELT-123"
            
        db = MockDB(mapping=DummyMapping())
        identity = await IdentityResolver.resolve("120214406", "HELLERMANN(INDIA)", db)
        
        assert identity.resolution_status == "REQUIRES_MPN_MAPPING"
        assert IdentityResolver.can_lookup_lifecycle(identity) is False

    @pytest.mark.asyncio
    async def test_ipn_with_verified_mapping_allowed(self):
        class DummyMapping:
            verification_status = "VERIFIED"
            manufacturer_part_number = "BELT-123"
            
        db = MockDB(mapping=DummyMapping())
        identity = await IdentityResolver.resolve("120214406", "HELLERMANN(INDIA)", db)
        
        assert identity.resolution_status == "RESOLVED"
        assert identity.manufacturer_part_number == "BELT-123"
        assert IdentityResolver.can_lookup_lifecycle(identity) is True

    @pytest.mark.asyncio
    async def test_missing_manufacturer_blocked(self):
        db = MockDB()
        identity = await IdentityResolver.resolve("LM339PT", "", db)
        
        assert identity.resolution_status == "MISSING_DATA"
        assert IdentityResolver.can_lookup_lifecycle(identity) is False

    @pytest.mark.asyncio
    async def test_ambiguous_manufacturers_blocked(self):
        db = MockDB()
        identity = await IdentityResolver.resolve("LM339PT", "Analog Devices, Maxim", db)
        
        assert identity.resolution_status == "AMBIGUOUS"
        assert IdentityResolver.can_lookup_lifecycle(identity) is False
