"""Source connectors. Add a new one here and in contract sources.yaml."""

from worldmodel_data.connectors.ai_use import AnthropicAEI, EurostatAI, MicrosoftAIDiffusion
from worldmodel_data.connectors.base import Connector, ConnectorError
from worldmodel_data.connectors.cia_factbook import CIAFactbook
from worldmodel_data.connectors.internet import OoklaSpeedtest
from worldmodel_data.connectors.climate import CCKP, CCKPNormals, GDACS, GISTEMP, IBTrACS, NIWA7Station, NOAAEnso, NOAAGML, OWIDCO2, CarbonPricing, MfEGHG, NetZeroTracker, OWIDClimate
from worldmodel_data.connectors.seafloor import GEBCOGazetteer
from worldmodel_data.connectors.naturalearth import NaturalEarth
from worldmodel_data.connectors.seas import MarineRegionsEEZ, VatsimAirspace
from worldmodel_data.connectors.timezones import TimezoneBoundaries
from worldmodel_data.connectors.borders_then import CShapes
from worldmodel_data.connectors.first_peoples import CANativeLands, DPlaceEA, NativeLand, TribalCessions, USNativeLands
from worldmodel_data.connectors.sea_ice_map import NSIDCIceEdges
from worldmodel_data.connectors.conflict_events import ACLED, UCDPGED, UCDPCandidate
from worldmodel_data.connectors.wars import DeepState, KielUkraine, Oryx, UAClaimedLosses
from worldmodel_data.connectors.outages import IODA, CloudflareRadar, KeepItOn
from worldmodel_data.connectors.religion_conflict import RELAC, PewRestrictions
from worldmodel_data.connectors.sanctions_now import OpenSanctions
from worldmodel_data.connectors.military import GlobalFirepower, SIPRIArms
from worldmodel_data.connectors.crops import USDANASS
from worldmodel_data.connectors.cities import UNWUP, GeoNames, ILOEarnings, Numbeo, TomTomTraffic, WhereNext, WHOAirQuality
from worldmodel_data.connectors.coups import Coups
from worldmodel_data.connectors.crisiswatch import CrisisWatch
from worldmodel_data.connectors.education import UNDPHDR, Wittgenstein
from worldmodel_data.connectors.crises import CrisisHistory
from worldmodel_data.connectors.disease import (CDCNHSN, CDCNNDSS, ECDCERVISS, HMDSTMF, UKHSA, WHODON, DelphiFluView, NZNotifiable, NZWastewater, OpenDengue,
                                                 OWIDCovid, WHOFluNet, WHOGHODisease)
from worldmodel_data.connectors.crowd import ViEWS, Manifold, Metaculus, Polymarket
from worldmodel_data.connectors.pundits import PredictionArchive
from worldmodel_data.connectors.iea_data import IEAData
from worldmodel_data.connectors.health import HealthsitesOSM, HospitalCounts, NationalHospitals, OvertureHospitals
from worldmodel_data.connectors.history import Cliopatria, NOAAHazards, OWIDLongRun, WikidataHistory
from worldmodel_data.connectors.emdat import EMDAT
from worldmodel_data.connectors.forecasters import OECDEO, WorldBankGEP
from worldmodel_data.connectors.housing import BIS, OECD, DallasFedIHPD, IMFGDD
from worldmodel_data.connectors.imf_weo import IMFWEO
from worldmodel_data.connectors.imf_weo_history import IMFWEOHistory
from worldmodel_data.connectors.markets import JODI, ECBRates, EIAStocks, FedH10, FredMarkets, GIEStorage
from worldmodel_data.connectors.statsnz import StatsNZ
from worldmodel_data.connectors.laws import WBL, GunPolicy, NagerHolidays, RulesCurated, UNODCCrime, WorldPolicy, WorldPrisonBrief
from worldmodel_data.connectors.layers import GEMFaults, GVPVolcanoes, PlatesBird, USGSEarthquakes
from worldmodel_data.connectors.migration import UNHCR, UNIMS
from worldmodel_data.connectors.land import CouncilTrees, FarmGrid, GFWTreeCover, GHSLPopGrid, GHSLUrbanCentres, HYDELand, NZForestry, NZLCDB
from worldmodel_data.connectors.nature import (PSMSL, UNSDG, WDPA, BerkeleyEarth, EPPOPests, GRIIS, IUCNRedList, KoppenBeck,
                                                NatureCurated, NDGAIN, WAHISOutbreaks)
from worldmodel_data.connectors.house_prices import ABSDwellings, NZPropertySales
from worldmodel_data.connectors.my_tables import MyTables
from worldmodel_data.connectors.networks import GEMInfrastructure, HydroSHEDS, NERailways, NFDHRailFreight, SubmarineCables, Waterways
from worldmodel_data.connectors.nz import RBNZ, MBIEEnergy, NZCorrections
from worldmodel_data.connectors.owid import OWIDEnergy, OWIDGrapher
from worldmodel_data.connectors.people import CLDRLanguages, COWReligion, Glottolog, PewReligion
from worldmodel_data.connectors.tourism import NZTourism, UNESCOHeritage, UNTourism, WEFTTDI
from worldmodel_data.connectors.transport import (AirportTraffic, EurostatWaterways, NYFedGSCPI, OurAirports, PortWatch, ShippingLanes,
                                                   TAICInquiries, TransportCurated, UNCTADPortCalls, WorldPortIndex)
from worldmodel_data.connectors.port_goods import (BITRESeaFreight, CensusPortTrade, DfTPortFreight, EurostatPortGoods,
                                                   StatsNZPortTrade)
from worldmodel_data.connectors.turnout import IDEATurnout
from worldmodel_data.connectors.ucdp import UCDPConflicts
from worldmodel_data.connectors.pressures import EPR, ERA5Drought, SPEIBase, WFPPrices
from worldmodel_data.connectors.weather_grid import ERA5Monthly
from worldmodel_data.connectors.un_wpp import UNWPP
from worldmodel_data.connectors.us import (BEARegional, BLSLAUSCounty, CountyHealthRankings, EIASEDS, FHFAHPI, MITCountyElections,
                                          MITElections, NEAdmin1, USACS, USCensusPEP, USShapes, USUnemployment)
from worldmodel_data.connectors.voters import NZElectionTurnout, USCensusVoting
from worldmodel_data.connectors.wikidata import Wikidata
from worldmodel_data.connectors.places import WikidataPlaces
from worldmodel_data.connectors.outlook import FREDCycle, OECDCLI
from worldmodel_data.connectors.econ_monthly import OECDKEI, WBGEM
from worldmodel_data.connectors.econ_more import (BISMore, CreditRatings, EurostatHICP, EurostatLabour, FREDUS, ILOQuarterly, MBIEFuel,
                                                  OECDEcon, StatsNZConsents, TaxFoundation, TICPI, WBWGI)
from worldmodel_data.connectors.energy import EurostatPowerTrade, UNSDEnergy
from worldmodel_data.connectors.datacentres import OSMDataCentres
from worldmodel_data.connectors.renewables import GlobalRenewablesWatch
from worldmodel_data.connectors.extractive import WBGasFlaring, MiningPolygons
from worldmodel_data.connectors.mines import GEMCoalMines, GEMIronMines, MineProduction, WikidataMines
from worldmodel_data.connectors.fields import GEMOilGasFields, NSTAFields, NZPetroleumReserves, SodirFields, WikidataFields
from worldmodel_data.connectors.plants import GEMCementPlants, GEMSteelPlants, OSMIndustrySites
from worldmodel_data.connectors.power import Gridfinder, OSMPowerSites, WRIPowerPlants
from worldmodel_data.connectors.projects import EIA860M, GEMChemicals, GEMPower, NZInfraPipeline, OSMConstruction, UKREPD, WikidataProjects
from worldmodel_data.connectors.refining import EIARefineries
from worldmodel_data.connectors.shipyards import EurostatShipbuilding, FREDShipbuilding, NBSTransportEquipment, OSMShipyards, UNCTADShips
from worldmodel_data.connectors.heritage import OSMHistoricSites, WikidataHeritage
from worldmodel_data.connectors.weapons import SeshatMilitary
from worldmodel_data.connectors.ohm import OHMStates
from worldmodel_data.connectors.old_maps import HistoricalBasemaps, ItinereRoads
from worldmodel_data.connectors.port_weather import PortWeather
from worldmodel_data.connectors.sectors import BACI, FAOSTAT, IEAEV, ANZCommodityPrices, FAOFoodPrices, PinkSheet, USGSMinerals, WorldMiningData, WorldSteel
from worldmodel_data.connectors.wellbeing import ILOHours, NatixisGRI, RemoteLifeWork, WalkFreeGSI, WIDGender
from worldmodel_data.connectors.cycles import CyclesCurated
from worldmodel_data.connectors.weight import NHSGLP1, WeightCurated, WHOGHONcd
from worldmodel_data.connectors.world_bank_wdi import WorldBankWDI
from worldmodel_data.connectors.world_bodies import GlobalSanctions, IMFMona, UNGAVotes, UNTreaties, UNVetoes, WTODisputes
from worldmodel_data.connectors.zones import CelesTrakSatcat, NSIDCSeaIce

CONNECTORS: dict[str, type[Connector]] = {c.source_id: c for c in (
    UNWPP, IMFWEO, IMFWEOHistory, WorldBankWDI, OWIDEnergy, OWIDGrapher, CIAFactbook, Wikidata,
    Coups, UCDPConflicts, EMDAT, BIS, OECD, DallasFedIHPD, IMFGDD, NZPropertySales, ABSDwellings, MyTables, UNIMS, UNHCR, Wittgenstein, UNDPHDR,
    IDEATurnout, PlatesBird, GEMFaults, GVPVolcanoes, USGSEarthquakes, OECDEO, WorldBankGEP, EurostatAI, AnthropicAEI,
    MicrosoftAIDiffusion, RBNZ, NZCorrections, MBIEEnergy, USCensusVoting, NZElectionTurnout,
    GeoNames, UNWUP, WhereNext, ILOEarnings, ILOHours, WalkFreeGSI, WIDGender, RemoteLifeWork, NatixisGRI, Numbeo, WHOAirQuality, TomTomTraffic, MarineRegionsEEZ, VatsimAirspace, GEBCOGazetteer, NaturalEarth, TimezoneBoundaries, CShapes, TribalCessions, NativeLand, DPlaceEA, USNativeLands, CANativeLands, NSIDCIceEdges,
    UCDPGED, UCDPCandidate, ACLED, Oryx, UAClaimedLosses, DeepState, KielUkraine, PredictionArchive, IODA, CloudflareRadar, KeepItOn,
    OpenSanctions, GlobalFirepower, SIPRIArms, WikidataPlaces,
    UNGAVotes, UNVetoes, GlobalSanctions, IMFMona, WTODisputes, UNTreaties, CrisisWatch, NSIDCSeaIce, CelesTrakSatcat,
    NagerHolidays, WBL, UNODCCrime, RulesCurated, WorldPolicy, GunPolicy, WorldPrisonBrief,
    BACI, USGSMinerals, WorldMiningData, WorldSteel, FAOSTAT, PinkSheet, FAOFoodPrices, ANZCommodityPrices, IEAEV,
    OWIDCO2, OWIDClimate, NOAAGML, GISTEMP, NOAAEnso, IBTrACS, GDACS, CCKP, CCKPNormals, NetZeroTracker, CarbonPricing, NIWA7Station, MfEGHG, OoklaSpeedtest,
    ECBRates, FedH10, FredMarkets, GIEStorage, EIAStocks, JODI, StatsNZ,
    CLDRLanguages, Glottolog, COWReligion, PewReligion, RELAC, PewRestrictions, CrisisHistory, IEAData,
    Cliopatria, OWIDLongRun, WikidataHistory, NOAAHazards, WikidataHeritage, OSMHistoricSites, SeshatMilitary, OHMStates, HistoricalBasemaps, ItinereRoads,
    KoppenBeck, BerkeleyEarth, PSMSL, UNSDG, NDGAIN, GRIIS, IUCNRedList, EPPOPests, WAHISOutbreaks, WDPA, NatureCurated,
    PortWatch, PortWeather, NYFedGSCPI, UNCTADPortCalls, StatsNZPortTrade, EurostatPortGoods, DfTPortFreight, CensusPortTrade,
    BITRESeaFreight, WorldPortIndex, ShippingLanes, OurAirports, AirportTraffic, EurostatWaterways,
    TAICInquiries, TransportCurated,
    UNESCOHeritage, UNTourism, WEFTTDI, NZTourism, HydroSHEDS, Waterways, SubmarineCables, GEMInfrastructure, NERailways, NFDHRailFreight,
    HYDELand, GHSLUrbanCentres, GHSLPopGrid, FarmGrid, GFWTreeCover, CouncilTrees, NZLCDB, NZForestry,
    Polymarket, Metaculus, Manifold, ViEWS, WRIPowerPlants, Gridfinder, OSMPowerSites, EIARefineries, OSMDataCentres, GlobalRenewablesWatch, WBGasFlaring, MiningPolygons, MineProduction, GEMIronMines, GEMCoalMines, WikidataMines,
    SodirFields, NSTAFields, NZPetroleumReserves, GEMOilGasFields, WikidataFields, GEMSteelPlants, GEMCementPlants, OSMIndustrySites, OECDCLI, FREDCycle, OECDKEI, WBGEM,
    OECDEcon, BISMore, EurostatLabour, EurostatHICP, FREDUS, StatsNZConsents, WBWGI, TaxFoundation, CreditRatings, TICPI, ILOQuarterly, MBIEFuel,
    USCensusPEP, USACS, BEARegional, USUnemployment, BLSLAUSCounty, FHFAHPI, MITElections, MITCountyElections,
    CountyHealthRankings, EIASEDS, USShapes, NEAdmin1, USDANASS, UNSDEnergy, EurostatPowerTrade,
    WHOFluNet, NZWastewater, UKHSA, DelphiFluView, CDCNHSN, CDCNNDSS, ECDCERVISS, OWIDCovid, WHOGHODisease, OpenDengue,
    HMDSTMF, WHODON, NZNotifiable, WHOGHONcd, NHSGLP1, WeightCurated, CyclesCurated,
    HealthsitesOSM, OvertureHospitals, NationalHospitals, HospitalCounts, ERA5Drought, ERA5Monthly, SPEIBase, WFPPrices, EPR,
    GEMPower, GEMChemicals, EIA860M, UKREPD, NZInfraPipeline, WikidataProjects, OSMConstruction,
    UNCTADShips, FREDShipbuilding, EurostatShipbuilding, NBSTransportEquipment, OSMShipyards)}

__all__ = ["CONNECTORS", "Connector", "ConnectorError"]
